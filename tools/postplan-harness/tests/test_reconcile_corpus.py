"""Verdict corpus for gitutil.reconcile_remote_head, on real scratch repos.

Run as a script it prints "<case> <action> <kind>" per case, so the same file can be
copied into another checkout of the harness and the two outputs diffed."""
from __future__ import annotations

import os, pathlib, subprocess, sys, tempfile, time, types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE)); sys.path.insert(0, _HERE)
import runner
from harness import ciwatch, gitutil
from harness.state import HarnessError, RunResult, TerminalState
from test_stacked_child_merge import _fake_gh_api
from test_update_branch_merge import (
    _advance_master, _build_scenario, _commit_file, _evil_update_branch_merge, _fake_gh,
    _force_push_peer_head, _seed_outcome, _sh, _side_branch_merge, _update_branch_merge)

FETCH_DOWN = subprocess.CompletedProcess(
    ["git"], 128, "", "fatal: unable to access 'https://github.com/': Could not resolve host: github.com")
# netretry retries this one. It never retries FETCH_DOWN's "Could not resolve host".
FETCH_BLIP = subprocess.CompletedProcess(
    ["git"], 128, "", "ssh: connect to host github.com port 22: Connection timed out")
TIMEOUT = subprocess.TimeoutExpired(cmd="git", timeout=1)


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _is_fetch(a): return a == ["fetch", "origin"]      # the comparison fetch; the lease probe's differs
def _is_sub(name): return lambda a: a[0] == name
def _is_tree(a): return a[:2] == ["rev-parse", "--verify"] and a[-1].endswith("^{tree}")


def _faulty(match, fault, times=None):
    """Real git, except the first `times` matching calls (None = all) hit `fault`."""
    left = {"n": times}
    def run(args, cwd):
        if match(args) and left["n"] != 0:
            if left["n"] is not None:
                left["n"] -= 1
            if isinstance(fault, BaseException):
                raise fault
            return fault
        return gitutil._default_run_git(args, cwd)
    return run


def _head(repo): return _sh("rev-parse", "HEAD", cwd=repo)


def _wt_to_remote(s):
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    _sh("reset", "-q", "--hard", "origin/feat", cwd=s["wt"])
    return _head(s["wt"])


def _rebase_remote(s, onto="origin/master", then=None):
    """Force-push the expected series rebased onto `onto`; `then(peer)` edits it first."""
    p = s["peer"]
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "feat", s["old_head"], cwd=p)
    _sh("rebase", "-q", onto, cwd=p)
    if then:
        then(p)
    return _force_push_peer_head(s)


def _push_foreign(s):
    p = s["peer"]
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=p)
    _commit_file(p, "foreign.txt", "foreign\n", "foreign work")
    return _force_push_peer_head(s)


def _extra(p): _commit_file(p, "extra.txt", "x\n", "extra")
def _alter(p):
    (pathlib.Path(p) / "c.txt").write_text("changed\n")
    _sh("commit", "-q", "-a", "--amend", "--no-edit", cwd=p)
def _alter_binary(p):
    (pathlib.Path(p) / "x.bin").write_bytes(b"a\0EVIL")
    _sh("commit", "-q", "-a", "--amend", "--no-edit", cwd=p)
def _squash(p):
    _sh("reset", "-q", "--soft", "origin/master", cwd=p)
    _sh("commit", "-q", "-m", "squashed", cwd=p)


def _conflict_merge_in_wt(s):
    """master gains a clashing a.txt; the worktree merges it with a hand-written fix."""
    p, wt = s["peer"], s["wt"]
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "master", "origin/master", cwd=p)
    _commit_file(p, "a.txt", "master\n", "M2 clashes with a.txt")
    _sh("push", "-q", "origin", "master", cwd=p)
    _sh("fetch", "-q", "origin", cwd=wt)
    assert subprocess.run(["git", "merge", "-q", "origin/master"], cwd=wt,
                          capture_output=True).returncode == 1
    (pathlib.Path(wt) / "a.txt").write_text("a\nmaster\n")
    _sh("add", "a.txt", cwd=wt); _sh("commit", "-q", "-m", "merge master", cwd=wt)
    return _head(wt)


def _plain(remote_fn, run_git=None, **kw):             # local == expected
    return lambda s: dict(local=s["old_head"], remote=remote_fn(s),
                          run_git=run_git() if run_git else None, **kw)


def _ub(make_local=_update_branch_merge, then=None, prep=None, after=None, run_git=None):
    """local = update-branch merge on expected; master advances; remote = rebased series."""
    def build(s):
        if prep:
            prep(s)
        make_local(s)
        local = _wt_to_remote(s)
        _advance_master(s, "m_later")
        remote = _rebase_remote(s, then=then)
        if after:
            local = after(s) or local
        return dict(local=local, remote=remote, run_git=run_git() if run_git else None)
    return build


def _two_merges(s):
    _update_branch_merge(s); _advance_master(s, "m_mid"); _update_branch_merge(s)


def _add_binary(s):
    wt = s["wt"]
    (pathlib.Path(wt) / "x.bin").write_bytes(b"a\0b1")
    _sh("add", "x.bin", cwd=wt); _sh("commit", "-q", "-m", "binary", cwd=wt)
    _sh("push", "-q", "origin", "feat", cwd=wt)
    s["old_head"] = _head(wt)


def _dirty(s): (pathlib.Path(s["wt"]) / "a.txt").write_text("dirty\n")


def _local_ahead(s):
    remote = _update_branch_merge(s)
    return dict(local=_commit_file(s["wt"], "l.txt", "l\n", "local work"), remote=remote)


def _conflict_remote(s):
    remote = _conflict_merge_in_wt(s)
    _sh("push", "-q", "origin", "HEAD:refs/heads/feat", cwd=s["wt"])
    _sh("reset", "-q", "--hard", s["old_head"], cwd=s["wt"])
    return remote


def _conflict_local(s):
    # The remote is rebased onto M1, before the clashing commit, so only the local side is impure.
    remote = _rebase_remote(s, onto=s["m1"])
    return dict(local=_conflict_merge_in_wt(s), remote=remote)


def _binary_altered(s):
    """local == expected; the remote rebased it and changed one binary file."""
    _add_binary(s)
    _advance_master(s, "m_later")
    return dict(local=s["old_head"], remote=_rebase_remote(s, then=_alter_binary))


def _binary_altered_both(s):
    """local and the remote agree on the changed binary, which expected never had."""
    c = _binary_altered(s)
    _wt_to_remote(s)
    _sh("commit", "-q", "--amend", "-m", "binary, reworded", cwd=s["wt"])
    return dict(c, local=_head(s["wt"]))


DIV, SF, UE = gitutil.REMOTE_DIVERGED_KIND, gitutil.SYNC_FAILED_KIND, gitutil.UNCOMMITTED_KIND
down = lambda f, m=_is_fetch, n=None: (lambda: _faulty(m, f, n))
def _gh_failed(tmp, pulls, **kw):
    return _fake_gh_api(tmp, pulls, rc=1, **kw)


CASES = {  # name: (builder, action, kind)
    # verdicts this change must leave alone
    "foreign_push": (_plain(_push_foreign), "diverged", DIV),
    "rebased_remote": (_plain(_rebase_remote), "synced", "-"),
    "update_branch_remote": (_plain(_update_branch_merge), "synced", "-"),
    "evil_merge_remote": (_plain(lambda s: _evil_update_branch_merge(s, "evil.txt")), "diverged", DIV),
    "conflict_merge_remote": (_plain(_conflict_remote), "diverged", DIV),
    "local_commit_ahead": (_local_ahead, "diverged", DIV),
    "ls_remote_timeout_push": (_plain(_push_foreign, down(TIMEOUT, _is_sub("ls-remote"))), "diverged", DIV),
    "fetch_retry_push": (_plain(_push_foreign, down(FETCH_BLIP, n=1)), "diverged", DIV),
    "first_fetch_failed_rebased": (_plain(_rebase_remote, down(TIMEOUT, n=1), no_retry=True), "synced", "-"),
    "stacked_child_unproven": (_plain(_push_foreign, allow=True, gh=_fake_gh_api), "diverged", DIV),
    "stacked_child_gh_failed": (_plain(_push_foreign, allow=True, gh=_gh_failed), "diverged", SF),
    "rebased_remote_binary": (_binary_altered, "diverged", DIV),
    "both_altered_binary": (_binary_altered_both, "diverged", DIV),
    # backlog#2795: a comparison that could not run
    "fetch_exit_push": (_plain(_push_foreign, down(FETCH_DOWN)), "diverged", SF),
    "fetch_timeout_push": (_plain(_push_foreign, down(TIMEOUT)), "diverged", SF),
    "fetch_oserror_push": (_plain(_push_foreign, down(OSError("boom"))), "diverged", SF),
    "first_fetch_failed_push": (_plain(_push_foreign, down(TIMEOUT, n=1), no_retry=True), "diverged", SF),
    "content_timeout_push": (_plain(_push_foreign, down(TIMEOUT, _is_tree)), "diverged", SF),
    "merge_tree_timeout": (_plain(lambda s: _evil_update_branch_merge(s, "evil.txt"),
                                  down(TIMEOUT, _is_sub("merge-tree"))), "diverged", SF),
    "range_diff_timeout": (_plain(lambda s: _rebase_remote(s, then=_alter),
                                  down(TIMEOUT, _is_sub("range-diff"))), "diverged", SF),
    # backlog#2677 item 1: local holds only update-branch merges, remote is the rebased series
    "ub_local_rebased": (_ub(), "synced", "-"),
    "ub_local_two_merges": (_ub(_two_merges), "synced", "-"),
    "ub_local_dirty": (_ub(after=_dirty), "diverged", UE),
    "ub_local_fetch_down": (_ub(run_git=down(FETCH_DOWN)), "diverged", SF),
    "ub_local_evil": (_ub(lambda s: _evil_update_branch_merge(s, "evil.txt")), "diverged", DIV),
    "ub_local_conflict": (_conflict_local, "diverged", DIV),
    "ub_local_extra_commit": (_ub(after=lambda s: _commit_file(s["wt"], "l.txt", "l\n", "local")), "diverged", DIV),
    "ub_local_side_branch": (_ub(lambda s: _side_branch_merge(s, "side")), "diverged", DIV),
    "ub_remote_extra": (_ub(then=_extra), "diverged", DIV),
    "ub_remote_altered": (_ub(then=_alter), "diverged", DIV),
    "ub_remote_squashed": (_ub(then=_squash), "diverged", DIV),
    "ub_remote_binary": (_ub(prep=_add_binary, then=_alter_binary), "diverged", DIV),
}


def _run_case(name, tmp):
    s = _build_scenario(tmp)
    c = CASES[name][0](s)
    real = gitutil.netretry.call_rc
    if c.get("no_retry"):
        gitutil.netretry.call_rc = lambda *a, **kw: a[0]()
    try:
        r = gitutil.reconcile_remote_head(
            42, s["old_head"], c["local"], "feat", s["wt"],
            gh_cmd=c["gh"](tmp, {}, head_sha=c["remote"]) if "gh" in c else _fake_gh(tmp, [c["remote"]]),
            run_git=c.get("run_git"), allow_stacked_child=c.get("allow", False))
    finally:
        gitutil.netretry.call_rc = real
    return s, c, r


@pytest.mark.parametrize("name", list(CASES))
def test_corpus_verdict(name, tmp_path):
    s, c, r = _run_case(name, tmp_path)
    _, action, kind = CASES[name]
    assert (r.action, r.error_kind if r.action == "diverged" else "-") == (action, kind), r.evidence
    if action == "synced":
        assert _head(s["wt"]) == c["remote"]
    else:   # nothing reset, and the lease is back on the last pushed head
        assert _head(s["wt"]) == c["local"]
        assert _sh("rev-parse", "origin/feat", cwd=s["wt"]) == s["old_head"]
    if kind == SF:
        assert "different content" not in r.evidence and "could not" in r.evidence

HELPERS = {   # each helper called with local == expected, on a foreign push
    "content_equivalent": lambda s, remote, **kw: gitutil.content_equivalent(
        s["old_head"], remote, s["wt"], **kw),
    "patch_series_equivalent": lambda s, remote, **kw: gitutil.patch_series_equivalent(
        s["old_head"], remote, s["wt"], **kw),
    "update_branch_merge_equivalent": lambda s, remote, **kw: gitutil.update_branch_merge_equivalent(
        s["old_head"], remote, s["wt"], **kw),
    "stacked_child_merge_equivalent": lambda s, remote, **kw: gitutil.stacked_child_merge_equivalent(
        s["old_head"], s["old_head"], remote, "feat", s["wt"], gh_cmd=s["gh_cmd"], **kw),
}


@pytest.mark.parametrize("helper", list(HELPERS))
def test_errors_separate_no_from_not_run(helper, tmp_path):
    s = _build_scenario(tmp_path)
    remote = _push_foreign(s)
    s["gh_cmd"] = _fake_gh_api(tmp_path, {})        # GitHub answers: no PR has this commit
    errors: list[str] = []
    assert not HELPERS[helper](s, remote, run_git=down(FETCH_DOWN)(), errors=errors)
    assert len(errors) == 1 and "Could not resolve host" in errors[0]
    assert errors[0].startswith(f"{helper}: ")
    errors = []
    assert not HELPERS[helper](s, remote, errors=errors)
    assert errors == []


@pytest.mark.parametrize("gh,cause", [
    (dict(rc=1), "gh api exited 1"),
    (dict(raw="not json"), "gh api did not answer with JSON"),
    (dict(raw="\n"), "gh api did not answer with JSON"),
    (dict(raw='{"message": "Not Found"}'), "gh api did not answer with a list of PRs"),
    (dict(sleep_secs=5), "gh api did not finish within 0.5 seconds"),
])
def test_errors_record_a_gh_lookup_that_broke(gh, cause, tmp_path, monkeypatch):
    s = _build_scenario(tmp_path)
    remote = _push_foreign(s)
    s["gh_cmd"] = _fake_gh_api(tmp_path, {}, **gh)
    if "sleep_secs" in gh:
        monkeypatch.setattr(gitutil, "GH_TIMEOUT", 0.5)
    errors: list[str] = []
    assert HELPERS["stacked_child_merge_equivalent"](s, remote, errors=errors) == ()
    assert errors == [f"stacked_child_merge_equivalent: {cause}"]


@pytest.mark.parametrize("helper", list(HELPERS))
def test_errors_word_a_timeout_without_the_python_command(helper, tmp_path):
    s = _build_scenario(tmp_path)
    remote = _push_foreign(s)
    s["gh_cmd"] = _fake_gh_api(tmp_path, {})
    slow = subprocess.TimeoutExpired(cmd=["git", "fetch", "origin"], timeout=120)
    errors: list[str] = []
    assert not HELPERS[helper](s, remote, run_git=down(slow)(), errors=errors)
    assert errors == [f"{helper}: git fetch did not finish within 120 seconds"]


def _update_branch_remote(s):
    """Push a merge of a newer master onto the pushed head, as GitHub's update button does."""
    p = s["peer"]
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "feat", s["old_head"], cwd=p)
    _sh("merge", "-q", "--no-ff", "--no-edit", "origin/master", cwd=p)
    return _force_push_peer_head(s)


GIT_BROKE = subprocess.CompletedProcess(["git"], 128, "", "fatal: unable to read tree 0123\nhint: x")
MERGE_TREE_BROKE = subprocess.CompletedProcess(["git"], 1, "", "merge-tree: 0123 - not something we can merge")
BROKEN_COMMANDS = [   # (push, helper, git subcommand, result)
    (_rebase_remote, "content_equivalent", "rev-parse", GIT_BROKE),
    (_rebase_remote, "patch_series_equivalent", "merge-base", GIT_BROKE),
    (_rebase_remote, "patch_series_equivalent", "rev-list", GIT_BROKE),
    (_rebase_remote, "patch_series_equivalent", "range-diff", GIT_BROKE),
    (_update_branch_remote, "update_branch_merge_equivalent", "rev-list", GIT_BROKE),
    (_update_branch_remote, "update_branch_merge_equivalent", "merge-base", GIT_BROKE),
    (_update_branch_remote, "update_branch_merge_equivalent", "merge-tree", MERGE_TREE_BROKE),
    (_update_branch_remote, "update_branch_merge_equivalent", "rev-parse", GIT_BROKE),
    (_push_foreign, "stacked_child_merge_equivalent", "merge-base", GIT_BROKE),
    (_push_foreign, "stacked_child_merge_equivalent", "rev-list", GIT_BROKE),
    (_rebase_remote, "_same_tree_on_remote_base", "merge-base", GIT_BROKE),
    (_rebase_remote, "_same_tree_on_remote_base", "merge-tree", GIT_BROKE),
    (_rebase_remote, "_same_tree_on_remote_base", "rev-parse", GIT_BROKE),
    (_push_foreign, "local_has_nothing_unpushed", "merge-base", GIT_BROKE),
]


@pytest.mark.parametrize("push,helper,sub,result", BROKEN_COMMANDS,
                         ids=[f"{helper}-{sub}" for _, helper, sub, _ in BROKEN_COMMANDS])
def test_errors_record_a_git_command_that_broke(push, helper, sub, result, tmp_path):
    s = _build_scenario(tmp_path)
    remote = push(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    s["gh_cmd"] = _fake_gh(tmp_path, [remote])
    call = HELPERS.get(helper) or (lambda s, remote, **kw: getattr(gitutil, helper)(
        s["old_head"], remote, s["wt"], **kw))
    errors: list[str] = []
    assert not call(s, remote, run_git=_faulty(_is_sub(sub), result), errors=errors)
    first = result.stderr.splitlines()[0]
    assert f"{helper}: git {sub} exited {result.returncode}: {first}" in errors


def test_errors_stay_empty_on_a_merge_conflict(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _update_branch_remote(s)
    errors: list[str] = []
    conflicted = subprocess.CompletedProcess(["git"], 1, "0123\n\nCONFLICT (content)\n", "")
    assert not HELPERS["update_branch_merge_equivalent"](
        s, remote, run_git=_faulty(_is_sub("merge-tree"), conflicted), errors=errors)
    assert errors == []


def test_watch_or_reuse_failed_fetch_is_sync_failed(tmp_path):
    s = _build_scenario(tmp_path)
    remote = _push_foreign(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, remote)             # a green CI on the unchecked sha must not be adopted
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None, timeout=30,
                                     verify_head=True, gh_cmd=_fake_gh(tmp_path, [remote]),
                                     run_git=down(FETCH_DOWN)())
    assert outcome.diverged is True
    assert outcome.error_kind == "sync-failed"
    assert _head(s["wt"]) == s["old_head"]


def _reclaim(s, run_git=None):
    logs: list[str] = []
    runner._reclaim_stale_lease(types.SimpleNamespace(worktree=s["wt"]), logs.append, "phase7",
                                ("origin", "feat", s["old_head"], s["old_head"]), run_git=run_git)
    return logs


def _lease(s): return _sh("rev-parse", "origin/feat", cwd=s["wt"])


def test_reclaim_failed_comparison_is_sync_failed(tmp_path):
    s = _build_scenario(tmp_path)
    _push_foreign(s)
    with pytest.raises(HarnessError) as ei:
        _reclaim(s, down(FETCH_DOWN)())
    assert ei.value.kind == "sync-failed"
    assert "different content" not in ei.value.detail
    assert "Could not resolve host" in ei.value.detail
    assert _lease(s) == s["old_head"]


def test_reclaim_foreign_tip_is_still_diverged(tmp_path):
    s = _build_scenario(tmp_path)
    _push_foreign(s)
    with pytest.raises(HarnessError) as ei:
        _reclaim(s)
    assert ei.value.kind == "remote-head-diverged"
    assert "different content" in ei.value.detail
    assert _lease(s) == s["old_head"]


@pytest.mark.parametrize("arm", ["local", "lease"])
def test_reclaim_refuses_a_changed_binary(tmp_path, arm):
    """range-diff prints "=" for two different edits of one binary file."""
    s = _build_scenario(tmp_path)
    _binary_altered(s)
    lease = s["old_head"]
    pre = lease if arm == "local" else _commit_file(s["wt"], "l.txt", "l\n", "local")
    with pytest.raises(HarnessError) as ei:
        runner._reclaim_stale_lease(types.SimpleNamespace(worktree=s["wt"]), lambda m: None,
                                    "phase7", ("origin", "feat", "" if arm == "local" else lease, pre))
    assert ei.value.kind == "remote-head-diverged"


def test_reclaim_adopts_owned_tip_after_one_failed_comparison(tmp_path, monkeypatch):
    s = _build_scenario(tmp_path)
    tip = _rebase_remote(s)
    assert tip != s["old_head"]
    monkeypatch.setattr(gitutil.netretry, "call_rc", lambda *a, **kw: a[0]())
    _reclaim(s, down(TIMEOUT, n=1)())
    assert _lease(s) == tip


def _sync_failed_result():
    r = RunResult(terminal=TerminalState.FAILED)
    r.error_kind, r.slug = "sync-failed", "feat"
    r.error = ("sync-failed: phase7: could not check remote head 11111111 against 22222222: "
               "content_equivalent: git fetch origin failed: fatal: Could not resolve host")
    return r


def test_sync_failed_help_never_offers_reset_hard():
    block = runner.human_block(_sync_failed_result(), 3, "/w/feat", "/tmp/log")
    assert "could not compare" in block and "Could not resolve host" in block
    for wrong in ("reset --hard", "Someone pushed", "different content"):
        assert wrong not in block


def test_sync_failed_result_line_names_the_comparison():
    r = _sync_failed_result()
    line = runner.verdict_line(r, runner.exit_code_for(r), "")
    assert "could not compare the folder" in line and "kind=sync-failed" in line
    assert "reset to it" not in line


# runner.py passes the reviewed SHA to both calls. The background watch moves the folder to
# the update-branch merge, then the remote becomes the reviewed series rebased.
def test_watch_or_reuse_adopts_rebased_series_after_background_merge(tmp_path):
    s = _build_scenario(tmp_path)
    merge_sha = _update_branch_merge(s)
    out = str(tmp_path / "out"); os.makedirs(out)
    _seed_outcome(out, merge_sha)
    bg = ciwatch.start_background_watch(s["wt"], 42, s["old_head"], out, timeout=5,
                                        settle_tries=1, settle_wait=0, verify_head=True,
                                        gh_cmd=_fake_gh(tmp_path, [merge_sha]))
    assert bg is not None and bg.sha == merge_sha and _head(s["wt"]) == merge_sha
    bg.done.wait(timeout=10)
    _advance_master(s, "m_later")
    rebased = _rebase_remote(s)
    _seed_outcome(out, rebased)
    outcome = ciwatch.watch_or_reuse(s["wt"], 42, s["old_head"], out, None, timeout=30,
                                     verify_head=True, gh_cmd=_fake_gh(tmp_path, [rebased]))
    assert outcome.diverged is False, outcome.evidence
    assert outcome.head_sha == rebased
    assert _head(s["wt"]) == rebased



def main():
    time.sleep = lambda s: None
    for name in CASES:
        with tempfile.TemporaryDirectory() as d:
            r = _run_case(name, pathlib.Path(d))[2]
        print(name, r.action, r.error_kind if r.action == "diverged" else "-")


if __name__ == "__main__":
    main()

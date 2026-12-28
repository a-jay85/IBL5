"""The red-CI rescue notice when the branch moves under ci-fix (backlog#2839).

Real scratch repos and the real reconcile, watch and cleanup code. Only the ci-fix loop
is replaced, by a function that makes the loop's own calls in the loop's order."""
from __future__ import annotations

import os, signal, stat, sys, threading, time, types

import pytest

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE)); sys.path.insert(0, _HERE)
import runner
from harness import ciwatch, gitutil
from harness.ciwatch import CiOutcome
from harness.state import HarnessError
from test_red_ci_rescue_runner import (  # noqa: F401  (dm_log is a fixture)
    PR, SETTLED_RED, STICKY, RescueGh, RescueGit, _dms, _rescue, dm_log)
from test_update_branch_merge import (
    _advance_master, _build_scenario, _commit_file, _force_push_peer_head, _sh)

FIX, CHILD, FOREIGN = "fix: ci-fix attempt 1", "feat: stacked child (#41)", "feat: second push (#43)"
# _rescue() replaces these with fakes, so fake_loop puts the real ones back.
REAL = [(m, n, getattr(m, n)) for m, n in (
    (gitutil, "reconcile_remote_head"), (ciwatch, "start_background_watch"),
    (ciwatch, "watch_or_reuse"), (ciwatch, "reap_background_watch"))]


class Killed(BaseException):
    pass


@pytest.fixture(autouse=True)
def _no_sleep(monkeypatch):
    monkeypatch.setattr(time, "sleep", lambda s: None)


def _head(repo): return _sh("rev-parse", "HEAD", cwd=repo)


def _push_on_top(s, name, subject):
    """A commit on the remote branch that this run did not make."""
    p = s["peer"]
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=p)
    _commit_file(p, name, name, subject)
    return _force_push_peer_head(s)


def _rebase_remote(s):
    p = s["peer"]
    _advance_master(s, "m_later")
    _sh("fetch", "-q", "origin", cwd=p)
    _sh("checkout", "-q", "-B", "feat", "origin/feat", cwd=p)
    _sh("rebase", "-q", "origin/master", cwd=p)
    return _force_push_peer_head(s)


def _gh_script(s, tmp_path):
    """`gh pr view` answers the live branch head; `gh api` calls any commit child PR #41."""
    f = tmp_path / "live-gh"
    f.write_text(
        "#!/usr/bin/env bash\n"
        'if [ "$1" = api ]; then sha="${2#*/commits/}"; sha="${sha%/pulls}"\n'
        '  printf \'[{"number":41,"merged_at":"t","merge_commit_sha":"%s","base":{"ref":"feat"}}]\' "$sha"\n'
        f'else git -C "{s["bare"]}" rev-parse refs/heads/feat; fi\n')
    f.chmod(f.stat().st_mode | stat.S_IEXEC)
    return [str(f)]


@pytest.fixture
def rescue(monkeypatch, tmp_path, dm_log):
    """rescue(loop, exc) runs the real rescue in a scratch worktree with one pushed ci-fix
    commit. `loop(s, sha, gh_cmd)` stands in for the part of ci-fix after its push."""
    (tmp_path / "repos").mkdir()
    s = _build_scenario(tmp_path / "repos")
    wt = s["wt"]
    monkeypatch.chdir(wt)
    git = RescueGit(head=s["old_head"])
    git.head = lambda: _head(wt)
    git.branch = lambda: "feat"
    git.push_remote = "origin"
    gh = RescueGh(checks=SETTLED_RED, sticky=STICKY)
    s["gh"], s["git"] = gh, git
    gh_cmd = _gh_script(s, tmp_path)

    def run(loop, exc=None):
        def fake_loop(*a, **k):
            for mod, name, fn in REAL:
                monkeypatch.setattr(mod, name, fn)
            sha = _commit_file(wt, "fix.txt", "fix\n", FIX)
            _sh("push", "-q", "origin", "feat", cwd=wt)
            s["fix"] = sha
            return loop(s, sha, gh_cmd)
        monkeypatch.setattr(runner, "_ci_fix_loop", fake_loop)
        kw = dict(gh=gh, git=git, watch=[CiOutcome(8, ["Lint"], "red")])
        if exc is None:
            s["result"] = _rescue(monkeypatch, tmp_path, **kw)
        else:
            with pytest.raises(exc) as e:
                _rescue(monkeypatch, tmp_path, **kw)
            s["exc"] = e.value
        return _notice(gh, dm_log)
    run.s = s
    return run


def _notice(gh, dm_log):
    return types.SimpleNamespace(comments=[c[2] for c in gh.comments], dms=_dms(dm_log),
                                 text="\n".join([c[2] for c in gh.comments] + gh.stickies)
                                 + _dms(dm_log))


def _assert_lists_only(n, sha):
    """The notice names the one ci-fix commit, by the short sha of `sha`, and no other."""
    assert n.comments, n.dms
    for body in n.comments:
        items = [ln for ln in body.splitlines() if ln.startswith("- `")]
        assert [i.split("` ")[1] for i in items] == [FIX]
        assert sha.startswith(items[0].split("`")[1])
    assert CHILD not in n.text and FOREIGN not in n.text
    assert "local to the worktree only" not in n.dms


def _reconcile_like_the_loop(s, sha, gh_cmd):
    r = runner._reconcile_or_restart(s["git"], s["gh"], lambda m: None, PR, sha, s["wt"],
                                     "phase7", stacked_restarts=0, gh_cmd=gh_cmd)
    s["verdict"] = (r.action, r.error_kind)
    runner._fail_closed_on_divergence(s["gh"], lambda m: None, PR, "phase7", r.evidence,
                                      disarm=True, kind=r.error_kind)


def _around_sync(monkeypatch, *, before=None, after=None):
    real = gitutil.sync_to_remote
    def sync(*a, **k):
        if before:
            before()
        out = real(*a, **k)
        if after:
            after()
        return out
    monkeypatch.setattr(gitutil, "sync_to_remote", sync)


@pytest.mark.parametrize("move", ["child", "rebase"])
def test_move_during_sync_lists_no_foreign_commit(monkeypatch, rescue, move):
    """Race 1: the sync lands on a commit nobody checked."""
    def loop(s, sha, gh_cmd):
        checked = _push_on_top(s, "child.txt", CHILD) if move == "child" else _rebase_remote(s)
        s["named"] = sha if move == "child" else checked
        _around_sync(monkeypatch, before=lambda: _push_on_top(s, "second.txt", FOREIGN))
        _reconcile_like_the_loop(s, sha, gh_cmd)
    n = rescue(loop, HarnessError)
    assert rescue.s["verdict"] == ("diverged", "unchecked-remote-head")
    assert _head(rescue.s["wt"]) not in (rescue.s["fix"], rescue.s["named"])
    _assert_lists_only(n, rescue.s["named"])


@pytest.mark.parametrize("when", ["before_reset", "after_reset"])
@pytest.mark.parametrize("move", ["child", "rebase"])
def test_sigterm_during_adoption_lists_no_child_commit(monkeypatch, rescue, dm_log, move, when):
    """Race 2: SIGTERM lands between reconcile's first fetch and the runner's handler."""
    handlers, at_exit = {}, {}
    monkeypatch.setattr(signal, "signal", lambda num, fn: handlers.__setitem__(num, fn))
    runner._install_sigterm_handler()
    monkeypatch.setattr(runner, "_active_git", None)
    monkeypatch.setattr(runner, "reap_live_groups", lambda: None)
    monkeypatch.setattr(runner, "_write_killed_line", lambda signum: None)

    def fake_exit(code):
        at_exit["notice"] = _notice(rescue.s["gh"], dm_log)
        raise Killed
    monkeypatch.setattr(runner.os, "_exit", fake_exit)

    def loop(s, sha, gh_cmd):
        checked = _push_on_top(s, "child.txt", CHILD) if move == "child" else _rebase_remote(s)
        s["named"] = sha if move == "child" else checked
        kill = lambda: handlers[signal.SIGTERM](signal.SIGTERM, None)
        _around_sync(monkeypatch, **{when.split("_")[0]: kill})
        _reconcile_like_the_loop(s, sha, gh_cmd)
    rescue(loop, Killed)
    _assert_lists_only(at_exit["notice"], rescue.s["named"])
    assert rescue.s["gh"].merges == []


def _ref(s): return _sh("rev-parse", "origin/feat", cwd=s["wt"])


def _reclaim(s, sha):
    git = types.SimpleNamespace(worktree=s["wt"])
    runner._reclaim_stale_lease(git, lambda m: None, "phase7", ("origin", "feat", sha, sha))


def test_kill_during_lease_reclaim_lists_no_foreign_commit(monkeypatch, rescue):
    """The ownership check's fetch puts a foreign tip in the tracking ref; the run stops
    before the lease is restored."""
    def loop(s, sha, gh_cmd):
        foreign = _push_on_top(s, "child.txt", FOREIGN)

        def killed(*a, **k):
            assert _ref(s) == foreign
            raise Killed
        monkeypatch.setattr(gitutil, "restore_tracking_ref", killed)
        _reclaim(s, sha)
    n = rescue(loop, Killed)
    _assert_lists_only(n, rescue.s["fix"])


@pytest.mark.parametrize("tip", ["foreign", "owned"])
def test_finished_lease_reclaim_leaves_no_record(rescue, tip):
    seen = {}

    def loop(s, sha, gh_cmd):
        moved = _push_on_top(s, "child.txt", FOREIGN) if tip == "foreign" else _rebase_remote(s)
        try:
            _reclaim(s, sha)
        except HarnessError:
            seen["refused"] = True
        seen["prior"] = gitutil.prior_heads(s["wt"])
        assert _ref(s) == (sha if tip == "foreign" else moved)
        raise Killed
    rescue(loop, Killed)
    assert seen == ({"refused": True, "prior": None} if tip == "foreign" else {"prior": None})


def test_failed_lease_restore_keeps_the_record(monkeypatch, rescue):
    monkeypatch.setattr(gitutil, "restore_tracking_ref", lambda *a, **k: False)

    def loop(s, sha, gh_cmd):
        _push_on_top(s, "child.txt", FOREIGN)
        _reclaim(s, sha)
    n = rescue(loop, HarnessError)
    _assert_lists_only(n, rescue.s["fix"])


def test_lease_reclaim_keeps_an_earlier_open_record(rescue):
    def loop(s, sha, gh_cmd):
        _push_on_top(s, "child.txt", FOREIGN)
        earlier = gitutil.PriorHeads("a" * 40, "b" * 40)
        key = gitutil._prior_key(s["wt"])
        gitutil._prior_heads[key] = earlier
        with pytest.raises(HarnessError):
            _reclaim(s, sha)
        s["kept"] = gitutil.prior_heads(s["wt"]) == earlier
        gitutil.forget_prior_heads(s["wt"])
        raise Killed
    rescue(loop, Killed)
    assert rescue.s["kept"]


def _watch(s, sha, gh_cmd, monkeypatch, tmp_path, *, on_watch=None, between=None):
    """The loop's re-watch block, with the CI poll replaced by a head change. The change
    waits for the second reconcile call, watch_or_reuse's first, to finish."""
    calls, go, real = [], threading.Event(), gitutil.reconcile_remote_head

    def counted(*a, **k):
        r = real(*a, **k)
        calls.append(r.action)
        if len(calls) == 2:
            go.set()
        return r
    monkeypatch.setattr(gitutil, "reconcile_remote_head", counted)

    def thread(bg, *a):
        go.wait(30)
        if on_watch:
            on_watch()
        ciwatch._write_outcome(bg, "head-changed", [], "moved")
    monkeypatch.setattr(ciwatch, "_watch_thread", thread)
    out = str(tmp_path / "out"); os.makedirs(out, exist_ok=True)
    bg = ciwatch.start_background_watch(s["wt"], PR, sha, out, verify_head=True, gh_cmd=gh_cmd)
    assert bg.sha == s["rebased"]          # the watch followed the rebase by itself
    if between:
        between()
    outcome = ciwatch.watch_or_reuse(s["wt"], PR, sha, out, bg, verify_head=True,
                                     gh_cmd=gh_cmd, allow_stacked_child=True)
    if outcome.stacked_child is not None:
        runner._restart_for_stacked_child(s["gh"], lambda m: None, PR, "phase7",
                                          outcome.stacked_child, prior_sha=sha)
    assert outcome.diverged
    runner._fail_closed_on_divergence(s["gh"], lambda m: None, PR, "phase7", outcome.evidence,
                                      disarm=True, kind=outcome.error_kind)


def test_child_after_watch_followed_a_rebase_names_current_shas(monkeypatch, rescue, tmp_path):
    """Race 3: ciwatch syncs to the rebased branch, then a child merges."""
    def loop(s, sha, gh_cmd):
        s["rebased"] = _rebase_remote(s)
        _watch(s, sha, gh_cmd, monkeypatch, tmp_path,
               on_watch=lambda: _push_on_top(s, "child.txt", CHILD))
    n = rescue(loop, runner.StackedChildAdopted)
    _assert_lists_only(n, rescue.s["rebased"])
    assert "Stacked child PR(s) #41 merged into this branch" in n.dms


def test_foreign_push_after_watch_followed_a_rebase_names_current_shas(monkeypatch, rescue, tmp_path):
    """Race 3 without a child: the runner still passes the sha from before the rebase."""
    def loop(s, sha, gh_cmd):
        s["rebased"] = _rebase_remote(s)
        _watch(s, sha, gh_cmd, monkeypatch, tmp_path,
               between=lambda: _push_on_top(s, "second.txt", FOREIGN))
    n = rescue(loop, HarnessError)
    assert rescue.s["exc"].kind == "remote-head-diverged"
    _assert_lists_only(n, rescue.s["rebased"])


def test_finished_ci_fix_ignores_an_open_record(monkeypatch, rescue):
    """The lists after a normal return feed the review that allows arming. A leftover
    record must not hide a ci-fix commit from it."""
    seen = {}
    monkeypatch.setattr(runner, "_rescue_interdiff_review", lambda *a: (
        seen.update(commits=a[5]) or {"files": [], "important": 1, "degraded": False,
                                      "skipped": None}))

    def loop(s, sha, gh_cmd):
        gitutil._open_prior_heads(s["wt"], s["old_head"], s["old_head"])
        return sha, CiOutcome(0, [], "green")
    n = rescue(loop)
    info = rescue.s["result"].res.red_ci_rescue
    assert [c.split(" ", 1)[1] for c in info["ci_fix_commits"]] == [FIX]
    assert seen.get("commits", info["ci_fix_commits"]) == info["ci_fix_commits"]
    _assert_lists_only(n, rescue.s["fix"])
    assert rescue.s["gh"].merges == []


def test_commit_after_a_finished_sync_is_still_listed(monkeypatch, rescue):
    """A finished sync closes the record, so a later ci-fix commit is not lost."""
    def loop(s, sha, gh_cmd):
        s["rebased"] = _rebase_remote(s)
        r = runner._reconcile_or_restart(s["git"], s["gh"], lambda m: None, PR, sha, s["wt"],
                                         "phase7", stacked_restarts=0, gh_cmd=gh_cmd)
        assert r.action == "synced"
        _commit_file(s["wt"], "fix2.txt", "fix2\n", "fix: ci-fix attempt 2")
        _sh("push", "-q", "origin", "feat", cwd=s["wt"])
        raise HarnessError("ci-fix-failed", "stopped after the second fix")
    n = rescue(loop, HarnessError)
    assert "fix: ci-fix attempt 2" in n.comments[0] and FIX in n.comments[0]


def test_record_from_before_ci_fix_is_dropped(rescue):
    s = rescue.s
    gitutil._open_prior_heads(s["wt"], s["m0"], s["m0"])

    def loop(s, sha, gh_cmd):
        raise HarnessError("ci-fix-failed", "stopped")
    _assert_lists_only(rescue(loop, HarnessError), s["fix"])


def _rec(s, local, expected, gh_cmd):
    return gitutil.reconcile_remote_head(PR, expected, local, "feat", s["wt"], gh_cmd=gh_cmd)


def test_second_reconcile_keeps_the_first_heads(monkeypatch, tmp_path):
    """After a sync to an unchecked commit, a second call must not record that commit."""
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path); old = s["old_head"]
    _rebase_remote(s)
    with monkeypatch.context() as m:
        _around_sync(m, before=lambda: _push_on_top(s, "second.txt", FOREIGN))
        assert _rec(s, old, old, gh_cmd).error_kind == "unchecked-remote-head"
    first = gitutil.prior_heads(s["wt"])
    assert first is not None and _head(s["wt"]) not in (first.local, first.pushed)
    assert _rec(s, _head(s["wt"]), old, gh_cmd).action == "diverged"
    assert gitutil.prior_heads(s["wt"]) == first


def test_match_clears_the_record_only_at_the_pushed_head(tmp_path):
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path); old = s["old_head"]
    gitutil._open_prior_heads(s["wt"], s["m0"], s["m0"])
    assert _rec(s, s["m1"], old, gh_cmd).action == "match"      # HEAD is elsewhere
    assert gitutil.prior_heads(s["wt"]) is not None
    assert _rec(s, old, old, gh_cmd).action == "match"
    assert gitutil.prior_heads(s["wt"]) is None


def test_folder_already_at_the_remote_head_leaves_no_open_record(tmp_path):
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path)
    remote = _rebase_remote(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    _sh("reset", "-q", "--hard", remote, cwd=s["wt"])
    with open(os.path.join(s["wt"], "a.txt"), "w") as f:
        f.write("edit\n")
    assert _rec(s, remote, s["old_head"], gh_cmd).action == "synced"
    assert gitutil.prior_heads(s["wt"]) is None

"""`gitutil.reconcile_remote_head`'s record of the heads from before an unproven move
(backlog#2839). Real scratch repos and the real reconcile code."""
from __future__ import annotations

import os, stat, sys

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE)); sys.path.insert(0, _HERE)
from harness import gitutil
from test_update_branch_merge import (
    _advance_master, _build_scenario, _commit_file, _force_push_peer_head, _sh)

PR = 41000
FOREIGN = "feat: second push (#43)"


def _prior(wt):
    """The open record for this folder, or None when HEAD and the tracking ref are trusted."""
    p = gitutil._prior_heads.get(gitutil._prior_key(wt))
    return p if p is not None and p.open else None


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


def _rec(s, local, expected, gh_cmd):
    return gitutil.reconcile_remote_head(PR, expected, local, "feat", s["wt"], gh_cmd=gh_cmd)


def test_second_reconcile_keeps_the_first_heads(monkeypatch, tmp_path):
    """After a sync to an unchecked commit, a second call must not record that commit."""
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path); old = s["old_head"]
    _rebase_remote(s)
    with monkeypatch.context() as m:
        _around_sync(m, before=lambda: _push_on_top(s, "second.txt", FOREIGN))
        assert _rec(s, old, old, gh_cmd).error_kind == "unchecked-remote-head"
    first = _prior(s["wt"])
    assert first is not None and _head(s["wt"]) not in (first.local, first.pushed)
    assert _rec(s, _head(s["wt"]), old, gh_cmd).action == "diverged"
    assert _prior(s["wt"]) == first


def test_match_clears_the_record_only_at_the_pushed_head(tmp_path):
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path); old = s["old_head"]
    gitutil._open_prior_heads(s["wt"], s["m0"], s["m0"])
    assert _rec(s, s["m1"], old, gh_cmd).action == "match"      # HEAD is elsewhere
    assert _prior(s["wt"]) is not None
    assert _rec(s, old, old, gh_cmd).action == "match"
    assert _prior(s["wt"]) is None


def test_folder_already_at_the_remote_head_leaves_no_open_record(tmp_path):
    s = _build_scenario(tmp_path); gh_cmd = _gh_script(s, tmp_path)
    remote = _rebase_remote(s)
    _sh("fetch", "-q", "origin", cwd=s["wt"])
    _sh("reset", "-q", "--hard", remote, cwd=s["wt"])
    with open(os.path.join(s["wt"], "a.txt"), "w") as f:
        f.write("edit\n")
    assert _rec(s, remote, s["old_head"], gh_cmd).action == "synced"
    assert _prior(s["wt"]) is None

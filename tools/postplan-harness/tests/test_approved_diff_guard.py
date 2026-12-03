"""The approved-diff guard: an owner approval keeps auto-merge on only while it covers the PR's own diff.

Diff cases run on a real scratch git repo. The gh side is a small fake that records disarms.
"""
from __future__ import annotations

import inspect
import os
import subprocess
import sys
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import approved_diff, armable
from harness.approved_diff import State
from harness.armable import evaluate
from harness.state import HarnessError
from tests.test_armable import inputs
from tests.test_netretry_push import _git as _live_git

PR = 7
FP_A = "a" * 40
FP_B = "b" * 40
HEAD_X = "1" * 40


# --- fakes -------------------------------------------------------------------------------

class Gh:
    def __init__(self, comments=(), *, armed=True, stuck=False, open_pr=PR, open_error=None):
        self.comments = list(comments)
        self.armed = armed
        self.stuck = stuck
        self.open_pr = open_pr
        self.open_error = open_error
        self.disables = []
        self.on_disable = lambda: None

    def pr_comments_json(self, pr):
        return list(self.comments)

    def pr_base_ref(self):
        return "master"

    def pr_open_number(self):
        if self.open_error:
            raise HarnessError("gh", self.open_error)
        return self.open_pr

    def pr_disable_auto_merge(self, pr):
        self.disables.append(pr)
        self.on_disable()
        if not self.stuck:
            self.armed = False

    def pr_auto_merge_armed(self, pr):
        return self.armed


class Git:
    def __init__(self, branch="feat"):
        self._branch = branch
        self.fetched = []

    def fetch_base(self, ref):
        self.fetched.append(ref)

    def branch(self):
        return self._branch


def _res(changed=False):
    return SimpleNamespace(approved_diff_changed=changed)


def _approval(head, fp, *, mode="approve", cid=1, at="2026-12-01T00:00:00Z"):
    return {"id": cid, "user": {"type": "User", "login": "owner"}, "author_association": "OWNER",
            "created_at": at,
            "body": f'Owner approved PR #{PR}: "ship it"\n'
                    f"<!-- owner-approve mode={mode} head={head} diff={fp} -->"}


def _carry(head, fp, src_fp, *, src=1, at="2026-12-02T00:00:00Z"):
    return {"id": 99, "user": {"type": "User", "login": "owner"}, "author_association": "OWNER",
            "created_at": at,
            "body": f"Approval carried.\n<!-- owner-approve-carry head={head} diff={fp} "
                    f"src={src} from={src_fp} -->"}


@pytest.fixture
def dms(monkeypatch, tmp_path):
    sent = []
    monkeypatch.setattr(runner, "_dm", lambda msg: sent.append(msg) or True)
    monkeypatch.setattr(runner, "_git_common_dir", lambda worktree: str(tmp_path / "common"))
    return sent


def _patch_state(monkeypatch, by_ref):
    """by_ref: a State for every head_ref, or a dict head_ref -> State."""
    def fake(gh, git, worktree, pr, log, head_ref="HEAD"):
        return by_ref[head_ref] if isinstance(by_ref, dict) else by_ref
    monkeypatch.setattr(runner, "_approved_diff_state", fake)


# --- a real scratch repo -----------------------------------------------------------------

def _g(repo, *args, check=True):
    return subprocess.run(["git", "-C", str(repo), *args], capture_output=True, text=True,
                          check=check).stdout.strip()


def _write(repo, lines):
    (repo / "f.txt").write_text("\n".join(lines) + "\n")


BASE = [f"line{i}" for i in range(1, 21)]


def _branch_lines(base):
    out = list(base)
    for i in (2, 3, 4):
        out[out.index(f"line{i}")] = f"keep{i}"
    out[out.index("line10")] = "branch10"
    return out


@pytest.fixture
def repo(tmp_path):
    """master: f.txt with line1..line20. feat: keep2..keep4 and branch10. Approved at feat's head."""
    r = tmp_path / "repo"
    r.mkdir()
    _g(r, "init", "-q", "-b", "master")
    _g(r, "config", "user.email", "t@example.com")
    _g(r, "config", "user.name", "t")
    _g(r, "config", "commit.gpgsign", "false")
    _write(r, BASE)
    _g(r, "add", "f.txt")
    _g(r, "commit", "-q", "-m", "base")
    _g(r, "checkout", "-q", "-b", "feat")
    _write(r, _branch_lines(BASE))
    _g(r, "commit", "-q", "-am", "feat")
    _g(r, "update-ref", "refs/remotes/origin/master", "master")
    head = _g(r, "rev-parse", "HEAD")
    fp = armable.current_diff_fingerprint("origin/master", "HEAD", str(r))
    assert fp and len(fp) == 40
    return SimpleNamespace(path=r, head=head, fp=fp)


def _master_then_merge(r, master_lines, resolved_lines):
    """Commit master_lines on master, then merge master into feat with resolved_lines."""
    _g(r, "checkout", "-q", "master")
    _write(r, master_lines)
    _g(r, "commit", "-q", "-am", "master moves")
    _g(r, "update-ref", "refs/remotes/origin/master", "master")
    _g(r, "checkout", "-q", "feat")
    _g(r, "merge", "--no-commit", "--no-ff", "master", check=False)
    _write(r, resolved_lines)
    _g(r, "add", "f.txt")
    _g(r, "commit", "-q", "-m", "merge master")


def _same_line_conflict(repo):
    master = list(BASE)
    master[master.index("line10")] = "master10"
    resolved = _branch_lines(BASE)
    resolved[resolved.index("branch10")] = "both10"
    _master_then_merge(repo.path, master, resolved)


# --- before every push ---------------------------------------------------------------------

def test_same_line_conflict_disarms_before_push(monkeypatch, repo, dms):
    _same_line_conflict(repo)
    gh = Gh([_approval(repo.head, repo.fp)])
    git = _live_git(monkeypatch, push=[(0, "")])
    monkeypatch.setattr(git, "fetch_base", lambda ref: None)
    pushes_at_disarm = []
    gh.on_disable = lambda: pushes_at_disarm.append(sum(1 for a in git.calls if a[0] == "push"))
    res = _res()
    git.before_push = runner._before_push_guard(gh, git, lambda m: None, res,
                                                worktree=str(repo.path))
    git.push()
    assert pushes_at_disarm == [0]
    assert sum(1 for a in git.calls if a[0] == "push") == 1
    assert res.approved_diff_changed is True
    assert len(dms) == 1


def test_equal_fingerprint_after_conflict_carries_and_stays_armed(repo, dms):
    master = list(BASE)
    master.insert(master.index("line10") + 1, "master-new")
    resolved = _branch_lines(BASE)
    resolved.insert(resolved.index("branch10") + 1, "master-new")
    _master_then_merge(repo.path, master, resolved)
    assert armable.current_diff_fingerprint("origin/master", "HEAD", str(repo.path)) == repo.fp
    gh = Gh([_approval(repo.head, repo.fp)])
    res = _res()
    runner._approved_diff_check(gh, Git(), lambda m: None, res, worktree=str(repo.path), pr=PR,
                                context="before a push", may_carry=True)
    assert gh.disables == []
    assert gh.armed is True
    assert res.approved_diff_changed is False
    assert dms == []


def test_unconfirmed_disarm_raises_before_push(monkeypatch, dms):
    _patch_state(monkeypatch, State("uncovered", FP_B, FP_A, HEAD_X))
    gh = Gh(stuck=True)
    git = _live_git(monkeypatch, push=[(0, "")])
    git.before_push = runner._before_push_guard(gh, git, lambda m: None, _res(), worktree="/w")
    with pytest.raises(HarnessError) as ei:
        git.push()
    assert ei.value.kind == "approved-diff-disarm"
    assert len(gh.disables) == 2
    assert not any(a[0] == "push" for a in git.calls)


def test_before_push_pr_read_failure_blocks_push(monkeypatch, dms):
    gh = Gh(open_error="HTTP 502")
    git = _live_git(monkeypatch, push=[(0, "")])
    git.before_push = runner._before_push_guard(gh, git, lambda m: None, _res(), worktree="/w")
    with pytest.raises(HarnessError) as ei:
        git.push()
    assert ei.value.kind == "approved-diff-read"
    assert not any(a[0] == "push" for a in git.calls)


# --- the DM --------------------------------------------------------------------------------

def test_same_line_conflict_dm_names_only_delta(repo):
    _same_line_conflict(repo)
    delta = approved_diff.own_diff_delta(str(repo.path), "origin/master", repo.head)
    assert "+both10" in delta
    assert "f.txt" in delta
    for unchanged in ("keep2", "keep3", "keep4"):
        assert unchanged not in delta
    msg = approved_diff.reok_message(PR, State("uncovered", FP_B, FP_A, repo.head), delta,
                                     "before a push")
    assert "+both10" in msg and "keep3" not in msg


def test_delta_ignores_hunk_line_numbers(repo):
    _master_then_merge(repo.path, [f"top{i}" for i in range(5)] + BASE,
                       [f"top{i}" for i in range(5)] + _branch_lines(BASE))
    assert armable.current_diff_fingerprint("origin/master", "HEAD", str(repo.path)) == repo.fp
    assert approved_diff.own_diff_delta(str(repo.path), "origin/master", repo.head) == ""


def test_delta_keeps_content_line_that_looks_like_hunk_header():
    old = approved_diff._normalized("diff --git a/f b/f\n@@ -1 +1 @@\n+@@ -1 +1 @@ alpha\n")
    new = approved_diff._normalized("diff --git a/f b/f\n@@ -9 +9 @@\n+@@ -1 +1 @@ beta\n")
    delta = approved_diff._delta_lines(old, new)
    assert "now: +@@ -1 +1 @@ beta" in delta
    assert "was: +@@ -1 +1 @@ alpha" in delta


def test_missing_approved_head_dms_without_delta(tmp_path, dms):
    r = tmp_path / "empty"
    r.mkdir()
    _g(r, "init", "-q")
    assert approved_diff.own_diff_delta(str(r), "origin/master", "f" * 40) is None
    runner._approved_diff_notify(Gh(), Git(), lambda m: None, worktree=str(r), pr=PR,
                                 state=State("uncovered", FP_B, FP_A, ""), context="before a push")
    assert len(dms) == 1
    assert f"delta unavailable. Approved diff {FP_A}, new diff {FP_B}." in dms[0]
    assert f'bin/owner-approve {PR} "<your words>"' in dms[0]


def test_reok_dm_sent_once_per_fingerprint(tmp_path):
    sent = []

    def send(m):
        sent.append(m)
        return True

    assert approved_diff.notify_once(tmp_path, PR, FP_B, "m1", send) is True
    assert approved_diff.notify_once(tmp_path, PR, FP_B, "m1", send) is False
    assert sent == ["m1"]
    assert approved_diff.notify_once(tmp_path, PR, "c" * 40, "m2", send) is True
    assert sent == ["m1", "m2"]


def test_reok_dm_capped_at_discord_limit():
    delta = "\n".join(f"now: +{'x' * 90} {i}" for i in range(500))
    msg = approved_diff.reok_message(PR, State("uncovered", FP_B, FP_A, HEAD_X), delta, "ctx")
    assert len(msg) <= 1900
    assert msg.endswith(f'To re-approve: bin/owner-approve {PR} "<your words>"')
    assert "more lines" in msg


# --- state words -----------------------------------------------------------------------------

def test_unreadable_fingerprint_disarms_and_never_carries(monkeypatch, dms):
    assert approved_diff.classify([_approval(HEAD_X, FP_A)], [], None).word == "unreadable"
    assert approved_diff.classify([_approval(HEAD_X, "unread")], [], FP_A).word == "unreadable"
    _patch_state(monkeypatch, State("unreadable", "", FP_A, HEAD_X))
    gh, res = Gh(), _res()
    runner._approved_diff_check(gh, Git(), lambda m: None, res, worktree="/w", pr=PR,
                                context="before a push", may_carry=True)
    assert gh.disables == [PR]
    assert res.approved_diff_changed is True
    assert len(dms) == 1


def test_fix_first_without_finish_is_not_approved():
    state = approved_diff.classify([_approval(HEAD_X, FP_A, mode="fix-first")], [], FP_B)
    assert state.word == "not-approved"


def test_carry_marker_fingerprint_is_covered():
    comments = [_approval(HEAD_X, FP_A), _carry("2" * 40, FP_B, FP_A)]
    assert approved_diff.classify(comments, [], FP_B).word == "covered"
    other_src = [_approval(HEAD_X, FP_A), _carry("2" * 40, FP_B, FP_A, src=5)]
    assert approved_diff.classify(other_src, [], FP_B).word == "uncovered"


def test_carry_eligible_disarms_but_leaves_flag_clear(monkeypatch, dms):
    _patch_state(monkeypatch, State("carry-eligible", FP_B, FP_A, HEAD_X))
    gh, res = Gh(), _res()
    runner._approved_diff_check(gh, Git(), lambda m: None, res, worktree="/w", pr=PR,
                                context="before a push", may_carry=True)
    assert gh.disables == [PR]
    assert res.approved_diff_changed is False
    assert dms == []


# --- rebase-only and held runs ---------------------------------------------------------------

def test_rebase_only_noop_catches_changed_head(monkeypatch, dms):
    _patch_state(monkeypatch, State("uncovered", FP_B, FP_A, HEAD_X))
    monkeypatch.setattr(runner, "_phase2_rebase", lambda git, res, log: (HEAD_X, "already current"))
    pushed = []
    monkeypatch.setattr(runner, "_push_with_lease_retry",
                        lambda *a, **k: pushed.append(1) or HEAD_X)
    git = SimpleNamespace(head=lambda: HEAD_X, diff_vs_base=lambda: "", branch=lambda: "feat",
                          fetch_base=lambda ref: None)
    gh, res = Gh(), _res()
    ro = runner._rebase_only_push(git, PR, "hold", "/w", "", lambda m: None, "/out", res,
                                  slug="s", live=True, state_dir="/sd", plan=None, gh=gh)
    assert ro["noop"] is True and ro["pushed"] is False
    assert pushed == []
    assert gh.disables == [PR]
    assert res.approved_diff_changed is True


def test_held_run_keeps_covered_owner_arm(monkeypatch):
    _patch_state(monkeypatch, State("covered", FP_A, FP_A, HEAD_X))
    gh = Gh()
    runner._held_run_disarm(gh, Git(), lambda m: None, live=True, worktree="/w", pr=PR, res=_res())
    assert gh.disables == []


def test_held_run_disarms_when_owner_fingerprint_unreadable(monkeypatch):
    _patch_state(monkeypatch, {"HEAD": State("unreadable", "", FP_A, HEAD_X),
                               "origin/feat": State("covered", FP_A, FP_A, HEAD_X)})
    gh = Gh()
    runner._held_run_disarm(gh, Git(), lambda m: None, live=True, worktree="/w", pr=PR, res=_res())
    assert gh.disables == [PR]


def test_held_run_disarms_when_remote_head_changed(monkeypatch):
    _patch_state(monkeypatch, {"HEAD": State("covered", FP_A, FP_A, HEAD_X),
                               "origin/feat": State("uncovered", FP_B, FP_A, HEAD_X)})
    gh = Gh()
    runner._held_run_disarm(gh, Git(), lambda m: None, live=True, worktree="/w", pr=PR, res=_res())
    assert gh.disables == [PR]


def test_held_run_arm_site_uses_helper():
    src = inspect.getsource(runner._run_pass)
    assert "_held_run_disarm(gh, git, log, live=live, worktree=worktree, pr=pr, res=res)" in src
    assert "gh.pr_disable_auto_merge(pr)  # held-run disarm" not in src


# --- arming and the final settle -------------------------------------------------------------

def test_changed_diff_adds_arming_hold():
    assert runner._reok_holds(_res(False)) == []
    holds = runner._reok_holds(_res(True))
    assert holds == [runner._REOK_HOLD]
    d = evaluate(inputs(reviewer_arming_holds=holds))
    c21 = next(c for c in d.conditions if c.number == 21)
    assert not d.armed
    assert c21.blocked and runner._REOK_HOLD in c21.reason
    assert 21 not in armable.SECOND_REVIEW_CLEARABLE


def test_final_settle_never_reports_armed_on_changed_diff(monkeypatch, dms):
    _patch_state(monkeypatch, State("covered", FP_A, FP_A, HEAD_X))
    assert runner._settle_approved_diff(Gh(), Git(), lambda m: None, _res(True), worktree="/w",
                                        pr=PR, armed=True) is False
    assert runner._settle_approved_diff(Gh(), Git(), lambda m: None, _res(False), worktree="/w",
                                        pr=PR, armed=True) is True
    _patch_state(monkeypatch, State("uncovered", FP_B, FP_A, HEAD_X))
    gh, res = Gh(), _res()
    assert runner._settle_approved_diff(gh, Git(), lambda m: None, res, worktree="/w", pr=PR,
                                        armed=False) is False
    assert gh.disables == [PR]
    assert res.approved_diff_changed is True


def test_covered_but_disarmed_dms_finish_command(monkeypatch, dms):
    _patch_state(monkeypatch, State("covered", FP_A, FP_A, HEAD_X))
    gh = Gh(armed=False)
    for _ in range(2):
        assert runner._settle_approved_diff(gh, Git(), lambda m: None, _res(), worktree="/w",
                                            pr=PR, armed=False) is False
    assert dms == [f"PR #{PR}: your approval covers the diff but auto-merge is off. "
                   f"To turn it on: bin/owner-approve {PR} --finish --detach"]
    assert gh.disables == []

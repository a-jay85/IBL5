"""Thread-rescue mode: `runner._thread_rescue_gate` and `runner._thread_rescue`.

The mode tests drive the real Phase 4.5 ingestion with a recording gh fake, a canned LLM
and a fake git. Commit and push are faked, so nothing leaves the test.
"""
from __future__ import annotations

import inspect
import json
import os
import subprocess
import sys
import types

import pytest

HARNESS_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, HARNESS_ROOT)

import runner
from harness import review_done
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.adapters.llm import FixtureLlm
from harness.state import HarnessError, RunResult, TerminalState, UsageLedger
from harness.thread_ingestion import PURPOSE

SLUG = "thread-rescue-slug"
PR = 2340
CID = 4074926171
HEAD0 = "a" * 40
HEAD1 = "b" * 40
FIX = '{"verdict": "FIX", "reason": "Added the guard"}'
DECLINE = '{"verdict": "DECLINE", "reason": "not a defect", "category": "wrong"}'


def _thread(body="<!-- label: important -->\n**Important** z"):
    return {"id": "PRRT_x", "commentId": CID, "isResolved": False, "isOutdated": False,
            "path": "ibl5/classes/X.php", "line": 4, "score": None, "body": body,
            "authorLogin": "a-jay85", "authorType": "User"}


class Git:
    def __init__(self):
        self._head = HEAD0

    def branch(self): return SLUG
    def head(self): return self._head
    def is_dirty(self): return False
    def changed_files(self, ref=None): return ["ibl5/classes/X.php"]
    def conformance_files(self): return ["ibl5/classes/X.php"]


class Gh(RecordingGh):
    """`stuck` keeps auto-merge on after a disable, the unconfirmed-disarm case."""

    def __init__(self, out_dir, *, threads=None, stuck=False, sticky=None):
        threads = [_thread()] if threads is None else threads
        super().__init__(out_dir, {"trusted_threads": threads, "pr_number": PR,
                                   "thread_ids": [t["commentId"] for t in threads]})
        self.armed = True
        self.stuck = stuck
        self.sticky = sticky
        self.order: list[str] = []

    def pr_exists(self): return True
    def pr_body(self): return ""
    def pr_auto_merge_armed(self, pr): return self.armed
    def pr_sticky_body(self, pr): return self.sticky
    def pr_arm_sticky_body(self, pr): return self.sticky

    def pr_sticky_verdict(self, pr, body):
        self.sticky = body
        return "1"

    def pr_disable_auto_merge(self, pr):
        self.order.append("disarm")
        if not self.stuck:
            self.armed = False
        super().pr_disable_auto_merge(pr)

    def resolve_review_thread(self, pr, comment_id, body):
        self.order.append("resolve")
        super().resolve_review_thread(pr, comment_id, body)

    def pr_review_done_inputs(self, pr, head=None):
        return {"current_tree": "c" * 40, "comments": []}

    def names(self):
        return [a["action"] for a in self.actions()]


@pytest.fixture
def stubs(monkeypatch):
    """Fake every call that would leave the process. `review` is the slim seat's answer."""
    seen = types.SimpleNamespace(fires=[], reviews=[],
                                 review={"files": [], "important": 0, "degraded": False,
                                         "skipped": None, "findings": []})

    def commit(git, worktree, message, log, **kw):
        git._head = HEAD1
        return HEAD1

    def push(git, log, phase, *, gh=None, **kw):
        gh.order.append("push")
        return HEAD1

    def review(git, gh, llm, worktree, plan, commits, pr, log):
        seen.reviews.append(commits)
        return dict(seen.review)

    def fire(*a, **kw):
        seen.fires.append(a)
        return {}

    monkeypatch.setattr(runner.fidelity, "fire_review_owed", fire)
    monkeypatch.setattr(runner, "_commit_with_gate_fix", commit)
    monkeypatch.setattr(runner, "_push_with_gate_fix", push)
    monkeypatch.setattr(runner, "_rescue_interdiff_review", review)
    monkeypatch.setattr(runner, "_first_parent_commits", lambda *a, **k: ["bbbbbbb fix: x"])
    monkeypatch.setattr(runner, "_merge_target", lambda git: "origin/master")
    return seen


def _rescue(tmp_path, gh, *, answer=FIX, git=None):
    llm = FixtureLlm(UsageLedger(), {PURPOSE: answer})
    lines: list[str] = []
    res = runner._thread_rescue(
        RunResult(terminal=TerminalState.FAILED, slug=SLUG), git or Git(), gh, llm, PR,
        str(tmp_path), lines.append, str(tmp_path), slug=SLUG, live=True,
        state_dir=str(tmp_path / "state"), plan=None)
    return types.SimpleNamespace(res=res, lines=lines, llm=llm)


def test_thread_rescue_fix_disarms_before_push(tmp_path, stubs, monkeypatch):
    holds = []
    monkeypatch.setattr(runner, "_plan_guard_hold_now", lambda gh, pr, log: holds.append(pr))
    gh = Gh(str(tmp_path))
    r = _rescue(tmp_path, gh)
    assert holds == [PR]  # the sticky alone carries the plan-guard hold to /pr-review
    assert gh.order == ["disarm", "push", "resolve"]
    assert r.res.thread_rescue["outcome"] == "pushed-awaiting-review"
    assert r.res.thread_rescue["pushed_head"] == HEAD1
    assert r.res.thread_rescue["fixed"] == 1
    assert r.res.terminal == TerminalState.REBASED_HELD


def test_thread_rescue_push_leaves_the_review_to_the_starter(tmp_path, stubs):
    gh = Gh(str(tmp_path))
    assert review_done.gate_state(gh, PR, lambda m: None)["state"] == "wait"
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["pushed_head"] == HEAD1
    assert stubs.fires == []


@pytest.mark.parametrize("answer,threads", [
    (FIX, None),
    (DECLINE, None),
    (FIX, []),
])
def test_thread_rescue_never_arms(tmp_path, stubs, monkeypatch, answer, threads):
    monkeypatch.setattr(runner.review_done, "gate_state",
                        lambda *a, **k: {"state": "pass", "why": "done"})
    gh = Gh(str(tmp_path), threads=threads)
    _rescue(tmp_path, gh, answer=answer)
    assert "pr_merge_auto" not in gh.names()
    if "push" in gh.order:
        assert gh.armed is False


def test_thread_rescue_slim_hold_declines_arm(tmp_path, stubs, monkeypatch):
    stubs.review = {"files": ["ibl5/classes/X.php"], "important": 1, "degraded": False,
                    "skipped": None, "findings": ["breaks the guard"]}
    gh = Gh(str(tmp_path), sticky="notes\nREADY\n" + runner.fidelity.STICKY_MARKER + "\n")
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["outcome"] == "slim-held"
    assert stubs.reviews == [["bbbbbbb fix: x"]]
    assert any("found 1 important finding(s): breaks the guard" in ln for ln in r.lines)
    monkeypatch.setattr(runner.review_done, "gate_state",
                        lambda *a, **k: {"state": "pass", "why": "done"})
    assert runner._arm_open_pr(gh, PR, r.lines.append, verdict="READY", source="t",
                               slim=None) is False
    assert "pr_merge_auto" not in gh.names()


def test_thread_rescue_finding_drops_the_old_review_key(tmp_path, stubs):
    """A PR armed by hand over a held sticky: the fix review finds as many problems as the
    sticky already shows, and its hold must outlive the key of the older review."""
    stubs.review = {"files": ["ibl5/classes/X.php"], "important": 1, "degraded": False,
                    "skipped": None, "findings": ["breaks the guard"]}
    slim = "<!-- slim-review: v1 important=1 degraded=0 -->"
    key = review_done.sticky_fp_line("1" * 40, "c" * 40)
    gh = Gh(str(tmp_path),
            sticky=f"notes\n{slim}\n{key}\n\nREADY\n{runner.fidelity.STICKY_MARKER}\n")
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["outcome"] == "slim-held"
    body = gh.pr_arm_sticky_body(PR)
    assert slim in body.splitlines()
    assert review_done.STICKY_FP_PREFIX not in body


def test_thread_rescue_decline_held_for_owner(tmp_path, stubs):
    gh = Gh(str(tmp_path))
    r = _rescue(tmp_path, gh, answer=DECLINE)
    assert gh.order == []
    assert gh.armed is True
    assert "pr_resolve_thread" not in gh.names()
    assert r.res.thread_rescue["outcome"] == "held-for-owner"
    assert r.res.thread_rescue["held_for_owner"] == [CID]
    assert r.res.thread_rescue["pushed_head"] is None
    assert stubs.fires == []


def test_thread_rescue_unconfirmed_disarm_blocks_push(tmp_path, stubs):
    gh = Gh(str(tmp_path), stuck=True)
    r = _rescue(tmp_path, gh)
    assert gh.order == ["disarm", "disarm"]
    assert "pr_resolve_thread" not in gh.names()
    assert r.res.thread_rescue["outcome"] == "disarm-unconfirmed"


def test_thread_rescue_push_failure_marks_held(tmp_path, stubs, monkeypatch):
    def fail(git, log, phase, *, gh=None, **kw):
        raise runner.HarnessError("push-failed", "remote rejected")

    monkeypatch.setattr(runner, "_push_with_gate_fix", fail)
    gh = Gh(str(tmp_path))
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["outcome"] == "push-failed"
    assert gh.armed is False
    assert any("arm: HELD" in line for line in r.lines)
    assert "pr_resolve_thread" not in gh.names()

    # A later push failing keeps the pushes that already landed.
    pushes = []

    def second_fails(git, log, phase, *, gh=None, **kw):
        pushes.append(phase)
        if len(pushes) > 1:
            raise runner.HarnessError("push-failed", "remote rejected")
        gh.order.append("push")
        return HEAD1

    monkeypatch.setattr(runner, "_push_with_gate_fix", second_fails)
    two = [_thread(), dict(_thread(), id="PRRT_y", commentId=CID + 1, path="ibl5/classes/Y.php")]
    gh = Gh(str(tmp_path), threads=two)
    r = _rescue(tmp_path, gh)
    assert len(pushes) == 2
    assert r.res.thread_rescue["outcome"] == "partial-push"
    assert r.res.thread_rescue["fixed"] == 1
    assert r.res.thread_rescue["pushed_head"] == HEAD1
    assert gh.armed is False and stubs.fires == []

    # A commit that fails before any push reports the error.
    def commit_fails(*a, **kw):
        raise runner.HarnessError("commit-failed", "hook denied")

    monkeypatch.setattr(runner, "_commit_with_gate_fix", commit_fails)
    r = _rescue(tmp_path, Gh(str(tmp_path)))
    assert r.res.thread_rescue["outcome"] == "fix-failed"


@pytest.mark.parametrize("kind", ["local-gate", "remote-head-diverged", "push-retry-cap"])
def test_thread_rescue_other_push_error_marks_held(tmp_path, stubs, monkeypatch, kind):
    """Past the disarm, a push error other than push-failed must not read as a pushed fix:
    the local commit moves HEAD, so a swallowed error would start review on an unpushed head."""
    def fail(git, log, phase, *, gh=None, **kw):
        raise runner.HarnessError(kind, "denied")

    monkeypatch.setattr(runner, "_push_with_gate_fix", fail)
    gh = Gh(str(tmp_path))
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["outcome"] == "push-failed"
    assert r.res.thread_rescue["pushed_head"] is None
    assert gh.armed is False
    assert any("arm: HELD" in line for line in r.lines)
    assert stubs.fires == []


@pytest.mark.parametrize("earlier_pushes", [0, 1])
def test_thread_rescue_secret_scan_tells_owner_then_raises(tmp_path, stubs, monkeypatch,
                                                           earlier_pushes):
    pushes, holds = [], []

    def push(git, log, phase, *, gh=None, **kw):
        pushes.append(phase)
        if len(pushes) > earlier_pushes:
            raise runner.HarnessError("secret-scan", "the commit stays local")
        return HEAD1

    monkeypatch.setattr(runner, "_push_with_gate_fix", push)
    monkeypatch.setattr(runner, "_plan_guard_hold_now", lambda gh, pr, log: holds.append(pr))
    two = [_thread(), dict(_thread(), id="PRRT_y", commentId=CID + 1, path="ibl5/classes/Y.php")]
    gh = Gh(str(tmp_path), threads=two)
    lines: list[str] = []
    with pytest.raises(runner.HarnessError) as exc:
        runner._thread_rescue(
            RunResult(terminal=TerminalState.FAILED, slug=SLUG), Git(), gh,
            FixtureLlm(UsageLedger(), {PURPOSE: FIX}), PR, str(tmp_path), lines.append,
            str(tmp_path), slug=SLUG, live=True, state_dir=str(tmp_path / "state"), plan=None)
    assert exc.value.kind == "secret-scan"
    assert gh.armed is False
    assert any("arm: HELD" in line for line in lines)
    assert holds == [PR] * earlier_pushes


def test_thread_rescue_no_important_threads_noop(tmp_path, stubs, monkeypatch):
    monkeypatch.setattr(runner.subprocess, "run",
                        lambda *a, **k: subprocess.CompletedProcess(a, 0, b"", b""))
    monkeypatch.setattr(runner.gitutil, "tracking_sha", lambda *a, **k: None)

    def gate(threads):
        gh = Gh(str(tmp_path), threads=threads)
        return runner._thread_rescue_gate(Git(), gh, SLUG, str(tmp_path), str(tmp_path), True,
                                          None, "isolated", lambda m: None)

    nit = _thread("<!-- label: nit -->\n**Nit** x")
    assert gate([nit]) == (False, "no important open threads", None)
    assert gate([_thread()]) == (True, "eligible", PR)
    gh = Gh(str(tmp_path))
    gh.fixture["thread_ids_error"] = True
    assert runner._thread_rescue_gate(Git(), gh, SLUG, str(tmp_path), str(tmp_path), True, None,
                                      "isolated", lambda m: None) == (False, "thread query failed", None)
    # A failed gate returns from inside the early branch, before the full path's PR copy.
    src = inspect.getsource(runner._run_pass)
    start = src.index("if thread_rescue:")
    block = src[start:src.index("phase2_merge_danger = None", start)]
    assert "not-eligible" in block and "return _finish(res, out_dir)" in block
    assert start < src.index("_pr_copy(")


def test_thread_rescue_second_query_failure_is_a_retry(tmp_path, stubs):
    """The gate's query passed and this one failed: nothing ran, so the tick must retry."""
    gh = Gh(str(tmp_path))
    gh.fixture["thread_ids_error"] = True
    r = _rescue(tmp_path, gh)
    assert r.res.thread_rescue["outcome"] == "not-eligible: thread query failed"
    assert gh.armed is True
    assert gh.order == [] and stubs.fires == []


def test_thread_rescue_result_line():
    res = RunResult(terminal=TerminalState.REBASED_HELD, pr_number=PR,
                    thread_rescue={"outcome": "held-for-owner"})
    line = runner.verdict_line(res, 0)
    assert line == (f"RESULT: post-plan REBASED — terminal=rebased-held PR #{PR}; thread rescue: held-for-owner; "
                    "rebased only if a push needed it, auto-merge not armed by this run.")
    assert json.loads(res.to_json())["thread_rescue"] == {"outcome": "held-for-owner"}
    assert "thread_rescue" not in json.loads(
        RunResult(terminal=TerminalState.REBASED_HELD).to_json())


# The real functions that `stubs` replaces, and the fail-safe paths around them.

def _g(repo, *args):
    return subprocess.run(
        ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "core.hooksPath=/dev/null",
         "-C", str(repo), *args], check=True, capture_output=True, text=True).stdout.strip()


def _commit_file(repo, name, subject):
    (repo / name).write_text(subject)
    _g(repo, "add", "-A")
    _g(repo, "commit", "-qm", subject)
    return _g(repo, "rev-parse", "HEAD")


def test_pr_auto_merge_armed_fails_closed(tmp_path, monkeypatch):
    gh = LiveGh(str(tmp_path), str(tmp_path), "b")
    monkeypatch.setattr(LiveGh, "_gh", lambda self, *a, **k: '{"autoMergeRequest": null}')
    assert gh.pr_auto_merge_armed(1) is False
    for text in ("{}", "not json", '{"autoMergeRequest": {"mergeMethod": "SQUASH"}}'):
        monkeypatch.setattr(LiveGh, "_gh", lambda self, *a, _t=text, **k: _t)
        assert gh.pr_auto_merge_armed(1) is True, text

    def boom(self, *a, **k):
        raise HarnessError("gh-failed", "x")
    monkeypatch.setattr(LiveGh, "_gh", boom)
    assert gh.pr_auto_merge_armed(1) is True


def test_first_parent_commits_error_is_visible(tmp_path):
    assert runner._first_parent_commits(str(tmp_path), HEAD0, HEAD1) == [runner.RED_CI_COMMITS_UNKNOWN]


def test_first_parent_commits_skips_master_after_rebase(tmp_path):
    repo = tmp_path / "r"
    repo.mkdir()
    _g(repo, "init", "-q", "-b", "master")
    _commit_file(repo, "a", "base")
    _g(repo, "checkout", "-qb", "f")
    pre = _commit_file(repo, "p", "pr")
    _g(repo, "checkout", "-q", "master")
    _commit_file(repo, "m", "m1")
    _g(repo, "update-ref", "refs/remotes/origin/master", "master")
    _g(repo, "checkout", "-q", "f")
    _commit_file(repo, "x", "fix")
    _g(repo, "-c", "rebase.autoStash=false", "rebase", "-q", "origin/master")
    got = runner._first_parent_commits(str(repo), pre, _g(repo, "rev-parse", "HEAD"),
                                       master="origin/master")
    assert [line.split(" ", 1)[1] for line in got] == ["fix"]


@pytest.mark.parametrize("commits", [[runner.RED_CI_COMMITS_UNKNOWN], ["deadbee fix: x"]])
def test_rescue_interdiff_failure_is_degraded(tmp_path, commits):
    out = runner._rescue_interdiff_review(
        None, None, None, str(tmp_path), None, commits, 1, lambda m: None)
    assert out["degraded"] is True


def test_delta_review_keeps_a_degraded_seat(monkeypatch):
    monkeypatch.setattr(runner, "_merge_target", lambda git: "origin/master")
    monkeypatch.setattr(runner, "_left_out_files", lambda *a: [])
    monkeypatch.setattr(runner, "_jsb_proof_check", lambda *a: None)
    monkeypatch.setattr(runner, "_slim_plan_text", lambda *a: "")
    monkeypatch.setattr(runner.jsb_proof, "harness_section", lambda proof: "")
    monkeypatch.setattr(runner.jsb_proof, "apply_hold", lambda rec, proof: rec)
    monkeypatch.setattr(runner.slim_review, "run", lambda *a, **k: {"important": [], "degraded": "x"})
    monkeypatch.setattr(runner.subprocess, "run", lambda *a, **k: types.SimpleNamespace(stdout="diff\n"))
    gh = types.SimpleNamespace(pr_meta=lambda: {}, pr_body=lambda: "")
    out = runner._delta_files_review(types.SimpleNamespace(branch=lambda: "b"), gh, None, ".",
                                     None, ["x"], lambda m: None, tag="t", pr=1)
    assert out["degraded"] is True


def test_stacked_conflict_never_rebases_onto_master():
    class StackedGit:
        def branch(self): return "f"
        def head(self): return HEAD0
        def merge_target(self): return "origin/parent"
        def fetch_base(self, base): pass
        def rebase_onto(self, base="origin/master"): raise HarnessError("rebase-conflict", "d")
        def autoresolve_stacked_rebase(self): raise AssertionError("fell back to origin/master")

    with pytest.raises(HarnessError):
        runner._phase2_rebase(StackedGit(), RunResult(terminal=TerminalState.FAILED), lambda m: None)

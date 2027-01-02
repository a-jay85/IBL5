"""Phase 7 ci-fix ships its fixes.

Drives `runner._ci_fix_loop` through its commit and push arms with scripted fakes:
characterization of today's stop paths (`char`), the denial-text log, stale-base
catch-up, the one-shot bun-audit catch-up, the prompt, and harness-applied PR-body
proposals. Every fake lives in this file.
"""
from __future__ import annotations

import json
import os
import re
import sys
import time
from types import SimpleNamespace

import pytest

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import runner
from harness import cifix, gitutil, merge_danger
from harness.ciwatch import CiOutcome
from harness.state import HarnessError, RunResult, TerminalState


# ---------------------------------------------------------------------------
# Fakes
# ---------------------------------------------------------------------------

class CiFixGit:
    """FakeGit from test_adr_draft_on_denial.py, extended for _ci_fix_loop. push() and
    push_ff() share one scripted error queue and one counter, so a test stays valid
    whichever of the two the loop calls."""

    def __init__(self, push_errors=None, head_shas=None, proof_ok=True):
        self.push_errors = list(push_errors or [])
        self.head_shas = list(head_shas or ["a" * 40])
        self.proof_ok = proof_ok
        self.pushes = 0
        self.rebases = 0
        self.fetches = 0
        self.proofs = 0
        self.push_calls: list[str] = []
        self.rebase_error: HarnessError | None = None

    def branch(self): return "wt-slug"
    def head(self): return self.head_shas[min(self.rebases, len(self.head_shas) - 1)]
    def is_dirty(self): return False
    def diff_vs_base(self): return "diff --git a/x b/x\n"
    def changed_files(self, ref): return ["ibl5/classes/X.php"]

    def _push(self, method):
        self.push_calls.append(method)
        err = self.push_errors[self.pushes] if self.pushes < len(self.push_errors) else None
        self.pushes += 1
        if err:
            raise err
        return ""

    def push(self): return self._push("push")
    def push_ff(self): return self._push("push_ff")

    def capture_lostwork_pre(self, key): return True
    def fetch_base(self, base="origin/master"): self.fetches += 1

    def rebase_onto(self, base="origin/master"):
        if self.rebase_error:
            raise self.rebase_error
        self.rebases += 1

    def prove_lostwork(self, key):
        self.proofs += 1
        return (True, "TREE-EQUIVALENT") if self.proof_ok else (False, "TREE DIVERGED")


class CiFixGh:
    def __init__(self, body=""):
        self.body = body
        self.comments: list[tuple] = []
        self.body_edits: list[tuple] = []
        self.disarmed: list = []
        self.checks: list[dict] = []
        # Baseline-guard reads: a probe that reaches the guard sees no label and no e2e run.
        self.fresh_labels: list[str] = []
        self.e2e_runs: list[dict] = []
        self.label_calls: list[tuple] = []

    def pr_has_label_fresh(self, pr, label): return label in self.fresh_labels
    def e2e_runs_for_sha(self, sha): return list(self.e2e_runs)
    def pr_comments_json(self, pr): return []
    def pr_label_remove(self, pr, label): self.label_calls.append(("remove", label)); return True
    def pr_label_add_checked(self, pr, label): self.label_calls.append(("add", label)); return True
    def post_review_summary(self, pr, title, body): self.comments.append((pr, title, body))
    def pr_edit_body(self, pr, body): self.body_edits.append((pr, body))
    def pr_checks_json(self, pr):
        """`checks` is a fixed list, or a list of per-call lists (last one repeats)."""
        if self.checks and isinstance(self.checks[0], list):
            return list(self.checks.pop(0) if len(self.checks) > 1 else self.checks[0])
        return list(self.checks)
    def run_log_failed(self, run_id, job_id, dest): pass
    def run_rerun_failed(self, run_id): pass
    def pr_body_fresh(self, *a, **kw): return self.body
    def merge_state_status(self, pr): return "CLEAN"
    def pr_disable_auto_merge(self, pr): self.disarmed.append(pr)


class ScriptedLlm:
    def __init__(self, side_effects=None):
        self.calls: list[tuple] = []
        self.side_effects = list(side_effects or [])

    def call_tooled(self, purpose, model, prompt, **kw):
        self.calls.append((purpose, prompt, kw))
        idx = len(self.calls) - 1
        if idx < len(self.side_effects) and self.side_effects[idx]:
            self.side_effects[idx](kw)
        return ""


class MetaLogGh(CiFixGh):
    """CiFixGh whose run_log_failed writes a scripted `gh run view --log-failed` body.
    `logs` maps job_id -> text; a job_id absent from `logs` writes nothing."""

    def __init__(self, logs=None, body=""):
        super().__init__(body=body)
        self.logs = dict(logs or {})
        self.log_calls: list[tuple] = []
        self.reruns: list = []

    def run_rerun_failed(self, run_id):
        self.reruns.append(run_id)

    def run_log_failed(self, run_id, job_id, dest):
        self.log_calls.append((run_id, job_id))
        if job_id in self.logs:
            with open(dest, "w") as fh:
                fh.write(self.logs[job_id])
        return job_id in self.logs


# `gh run view --log-failed` prefixes each line with "<job>\t<step>\t" (live adapter:
# harness/adapters/ghad.py run_log_failed). Step names come from
# .github/workflows/pr-meta-checks.yml.
META_PROSE_LOG = ("Meta checks\tRun bin/check-prose (self-test + added lines)\t"
                  "2026-10-11T09:30:00.0000000Z .claude/rules/x.md:12 em-dash\n")
META_BODY_LOG = ("Meta checks\tRun bin/check-pr-manual-testing\t"
                 "2026-10-11T09:30:00.0000000Z missing Manual Testing section\n")
META_CHECKS_ROW = {"name": "Meta checks", "state": "FAILURE",
                   "link": "https://github.com/a/b/actions/runs/900/job/9001"}


def _run(monkeypatch, tmp_path, git, gh, llm, *, failed, commit=("b" * 40,),
         rewatch=(), res=None, run_started=None, live_watch=None):
    """Drive _ci_fix_loop in live mode with every external call faked. `commit` is a
    sequence of new SHAs or HarnessErrors, one per attempt. `rewatch` is the list of
    CiOutcomes watch_or_reuse hands back."""
    commits = list(commit)
    outcomes = list(rewatch)
    watched: list[str] = []
    lines: list[str] = []

    def fake_commit(git_, worktree, message, log, *, phase):
        nxt = commits.pop(0) if commits else ""
        if isinstance(nxt, BaseException):
            raise nxt
        return nxt

    last_lines: list[str] = []

    def fake_watch(worktree, pr, sha, out_dir, bg, **kw):
        watched.append(sha)
        last_lines.append(lines[-1] if lines else "")
        return outcomes.pop(0) if outcomes else CiOutcome(-1, [], "exhausted")

    monkeypatch.setattr(runner, "_commit_with_gate_remediation", fake_commit)
    monkeypatch.setattr(runner.gitutil, "reconcile_remote_head",
                        lambda *a, **kw: SimpleNamespace(action="noop", remote_sha="",
                                                         evidence=""))
    monkeypatch.setattr(runner.ciwatch, "start_background_watch",
                        lambda *a, **kw: object())
    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse", fake_watch)
    monkeypatch.setattr(runner.ciwatch, "reap_background_watch", lambda *a, **kw: None)
    # A no-change attempt reaches the rerun probe, which sleeps and watches live.
    monkeypatch.setattr(runner.time, "sleep", lambda s: None)
    live_last: list[str] = []

    def fake_live(*a, **kw):
        live_last.append(lines[-1] if lines else "")
        return live_watch or CiOutcome(-1, [], "probe not scripted")

    monkeypatch.setattr(runner.ciwatch, "watch_live", fake_live)
    res = res if res is not None else RunResult(terminal=TerminalState.FAILED)
    out = runner._ci_fix_loop(git, gh, llm, lines.append, res, worktree=None, pr=4242,
                              sha="a" * 40, outcome=CiOutcome(8, list(failed), "red"),
                              out_dir=str(tmp_path), mode="live", fixture={},
                              run_started=(time.time() if run_started is None
                                           else run_started))
    return SimpleNamespace(out=out, res=res, lines=lines, watched=watched,
                           last_lines=last_lines, live_last=live_last)


def _has(lines, needle):
    return any(needle in ln for ln in lines)


def _trail_text(gh):
    return "\n".join(body for _pr, _title, body in gh.comments)


# ---------------------------------------------------------------------------
# Characterization: today's Phase 7 commit and push failure paths
# ---------------------------------------------------------------------------

def test_rewatch_after_a_fix_push_logs_the_wait_last(monkeypatch, tmp_path):
    """bin/post-plan-fleet reads a killed run as a plain wait only from the last line."""
    r = _run(monkeypatch, tmp_path, CiFixGit(), CiFixGh(), ScriptedLlm(), failed=["PHPUnit"],
             rewatch=(CiOutcome(0, []),))
    assert r.watched
    assert [ln[:33] for ln in r.last_lines] == [
        f"phase7: watching CI for {sha[:8]} " for sha in r.watched]


@pytest.mark.parametrize("reused", [True, False])
def test_phase7_rewatch_logs_the_wait_last(monkeypatch, tmp_path, reused):
    sha, lines, seen = "c" * 40, [], []
    monkeypatch.setattr(runner.ciwatch, "start_background_watch",
                        lambda *a, **kw: SimpleNamespace(sha=sha) if reused else None)
    monkeypatch.setattr(runner.ciwatch, "reap_background_watch", lambda *a, **kw: None)
    monkeypatch.setattr(runner.ciwatch, "watch_or_reuse",
                        lambda *a, **kw: seen.append(lines[-1:]) or CiOutcome(0, []))
    runner._phase7_rewatch(CiFixGh(), lines.append,
                           RunResult(terminal=TerminalState.FAILED), None, 4242, sha,
                           str(tmp_path), time.time())
    want = ("phase7: reusing background CI watch for cccccccc" if reused
            else "phase7: watching CI for cccccccc (gh pr checks --watch)…")
    assert seen == [[want]]


def test_secret_scan_stop_at_commit_ends_the_run(monkeypatch, tmp_path):
    git, gh, llm = CiFixGit(), CiFixGh(), ScriptedLlm()
    with pytest.raises(HarnessError) as exc:
        _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"],
             commit=(HarnessError("secret-scan", "the fixer edited .gitleaks.toml"),))
    assert exc.value.kind == "secret-scan"
    assert git.pushes == 0


def test_char_commit_error_breaks_without_claiming_a_commit(monkeypatch, tmp_path):
    git, gh, llm = CiFixGit(), CiFixGh(), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"],
             commit=(HarnessError("local-gate", "pre-commit-hook: denied"),))
    assert len(llm.calls) == 1
    assert git.pushes == 0
    assert _has(r.lines, "outcome=error:local-gate")
    assert _has(r.lines, "ci-fix: no commit was made")
    assert not _has(r.lines, "ci-fix commit is LOCAL")
    assert "attempt 1: error:local-gate" in _trail_text(gh)


def test_char_push_local_gate_breaks_and_keeps_ci_head(monkeypatch, tmp_path):
    git = CiFixGit(push_errors=[
        HarnessError("local-gate", "git push: pre-push-adr-hook: ADR required")])
    gh, llm = CiFixGh(), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"])
    assert len(llm.calls) == 1
    assert r.res.ci_head != "b" * 40
    assert r.watched == []
    assert _has(r.lines, "outcome=error:local-gate")


def test_char_remote_head_diverged_reraises_from_push(monkeypatch, tmp_path):
    git = CiFixGit(push_errors=[HarnessError("remote-head-diverged", "x")])
    with pytest.raises(HarnessError) as ei:
        _run(monkeypatch, tmp_path, git, CiFixGh(), ScriptedLlm(), failed=["PHPUnit"])
    assert ei.value.kind == "remote-head-diverged"


def test_char_successful_push_sets_ci_head_and_rewatches_new_sha(monkeypatch, tmp_path):
    git = CiFixGit(head_shas=["b" * 40])
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), ScriptedLlm(), failed=["PHPUnit"],
             rewatch=[CiOutcome(0, [], "green")])
    assert r.res.ci_head == "b" * 40
    assert r.watched == ["b" * 40]
    assert _has(r.lines, "outcome=fixed")


def test_stacked_child_at_cifix_rewatch_raises_adopted(monkeypatch, tmp_path):
    git, gh = CiFixGit(head_shas=["b" * 40]), CiFixGh()
    monkeypatch.setattr(runner.fidelity, "verdict_path",
                        lambda pr: str(tmp_path / "verdict.md"))
    child = gitutil.Reconcile("stacked-child", "c" * 40, "ev", child_prs=(41,))
    with pytest.raises(runner.StackedChildAdopted) as exc:
        _run(monkeypatch, tmp_path, git, gh, ScriptedLlm(), failed=["PHPUnit"],
             rewatch=[CiOutcome(-1, [], "ev", head_sha="c" * 40, stacked_child=child)])
    assert exc.value.phase == "phase7"
    assert exc.value.child_prs == (41,)
    assert exc.value.prior_sha == "b" * 40
    assert gh.disarmed == [4242]


class RerunGh(CiFixGh):
    """CiFixGh that records which failed runs the rerun probe re-ran."""

    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.reruns: list = []

    def run_rerun_failed(self, run_id): self.reruns.append(run_id); return True


def test_char_probe_reruns_failed_run_on_no_change(monkeypatch, tmp_path):
    """Characterization: a no-change attempt reruns the failed run, then logs the probe
    outcome. Catches deleting the `gh.run_rerun_failed(run_id)` call."""
    gh = RerunGh()
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, ScriptedLlm(), failed=["PHPUnit"],
             commit=("",))
    assert gh.reruns == ["777"]
    assert _has(r.lines, "phase7 ci-fix rerun probe: outcome=")
    # bin/post-plan-fleet reads a killed run as a plain wait only from the last line.
    assert r.live_last == ["phase7: watching CI for aaaaaaaa (gh pr checks --watch)…"]


@pytest.mark.parametrize("red_after, proposal, calls", [
    (["PHPUnit", "E2E"], None, 1),                 # same reds, nothing new: stop
    (["All checks settled", "PHPUnit"], None, 1),  # E2E cleared, and a rollup is not a new red
    (["PHPStan"], None, 2),                        # a different red: try again
    (["PHPUnit"], "x\n<!-- no-adr: made up reason -->\n", 2),  # refused body: may correct it
])
def test_no_change_then_still_red_retries_only_with_something_new(
        monkeypatch, tmp_path, red_after, proposal, calls):
    def propose(kw):
        if proposal:
            with open(os.path.join(kw["add_dirs"][0], cifix_ship.PROPOSAL_FILENAME), "w") as fh:
                fh.write(proposal)

    gh, llm = RerunGh(body="x\n"), ScriptedLlm([propose])
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit", "E2E"],
             commit=("", ""), live_watch=CiOutcome(8, red_after, "red"))
    assert len(llm.calls) == calls
    assert _has(r.lines, "body proposal refused") == bool(proposal)
    assert _has(r.lines, "ci-fix stopped - attempt 1 changed nothing") == (calls == 1)
    assert ("ci-fix stopped - attempt 1 changed nothing" in _trail_text(gh)) == (calls == 1)
    assert gh.reruns == ["777"]
    assert r.out[1].exit_code == 8
    assert [t for _pr, t, _b in gh.comments] == [cifix.SURVIVOR_TITLE]


@pytest.mark.parametrize("link, rerun_works, said, unsaid", [
    ("https://github.com/a/b/actions/runs/777/job/7779", True,
     "still red after a rerun: PHPUnit", "not rerun"),
    ("https://github.com/a/b/actions/runs/777/job/7779", False,
     "still red, not rerun: PHPUnit", "after a rerun"),
    ("https://example.com/status", True, "still red, not rerun: PHPUnit", "after a rerun"),
])
def test_no_change_stop_note_says_whether_a_rerun_happened(
        monkeypatch, tmp_path, link, rerun_works, said, unsaid):
    class Gh(RerunGh):
        def run_rerun_failed(self, run_id): return rerun_works

    gh = Gh()
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE", "link": link}]
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, ScriptedLlm(), failed=["PHPUnit"],
             commit=("",), live_watch=CiOutcome(8, ["PHPUnit"], "red"))
    assert said in _trail_text(gh)
    assert unsaid not in _trail_text(gh)
    assert _has(r.lines, "ceiling reached - 1 attempt(s)")


def test_no_change_stop_note_names_the_attempt_that_gave_up(monkeypatch, tmp_path):
    """Attempt 1 gives up on PHPUnit and the rerun adds Meta checks. Attempt 2 clears Meta
    checks with a body edit, which moves no commit, so the stop must still name attempt 1."""
    monkeypatch.setattr(cifix_ship, "wait_for_fresh_meta_run", lambda *a, **kw: "green")
    gh = RerunGh(body=_BODY)
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    better = _BODY.replace("Old summary paragraph.", "New, clearer summary paragraph.")
    llm = ScriptedLlm([None, _write_proposal(better)])
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"], commit=("", ""),
             live_watch=CiOutcome(8, ["PHPUnit", _META], "red"))
    assert len(llm.calls) == 2
    assert _has(r.lines, "body proposal applied")
    assert ("ci-fix stopped - attempt 1 changed nothing; still red after a rerun: PHPUnit; "
            "2 LLM attempt(s) spent") in _trail_text(gh)


def test_no_change_stop_waits_for_a_rerun_still_in_progress(monkeypatch, tmp_path):
    """The probe can read the old red before GitHub registers the rerun. The stop re-reads
    CI first, so a rerun that then passes ends green."""
    def row(state):
        return [{"name": "PHPUnit", "state": state,
                 "link": "https://github.com/a/b/actions/runs/777/job/7779"}]

    class RerunningGh(RerunGh):
        def pr_checks_json(self, pr): return row("IN_PROGRESS" if self.reruns else "FAILURE")

    monkeypatch.setattr(runner, "_rederive_unsettled",
                        lambda *a, **kw: CiOutcome(0, [], "rerun passed"))
    gh, llm = RerunningGh(), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"],
             commit=("",), live_watch=CiOutcome(8, ["PHPUnit"], "stale red"))
    assert len(llm.calls) == 1
    assert r.out[1].exit_code == 0
    assert gh.comments == []


def test_no_change_then_moved_head_still_gets_an_attempt(monkeypatch, tmp_path):
    """A commit pushed during the rerun is new code, so the stop does not apply to it."""
    gh, llm = RerunGh(), ScriptedLlm()
    real = runner._reconcile_or_restart

    def reconcile(*a, **kw):
        if gh.reruns:
            return SimpleNamespace(action="synced", remote_sha="c" * 40, evidence="")
        return real(*a, **kw)

    monkeypatch.setattr(runner, "_reconcile_or_restart", reconcile)
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"],
         commit=("", ""), live_watch=CiOutcome(8, ["PHPUnit"], "red"))
    assert len(llm.calls) == 2


_PROSE_RECORDED = [{"name": "check-prose-since", "output": "x"}]


def _meta_run(monkeypatch, tmp_path, gh, *, failed, recorded):
    res = RunResult(terminal=TerminalState.FAILED)
    res.meta_check_failures = list(recorded)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=failed,
             commit=("b" * 40,), res=res)
    return r, llm


def test_char_meta_body_pass_skipped_still_runs_cifix(monkeypatch, tmp_path):
    """The body pass skips in phase 2, so nothing is recorded; ci-fix owns the proposal flow."""
    gh = MetaLogGh(logs={"9001": META_BODY_LOG})
    gh.checks = [META_CHECKS_ROW]
    _r, llm = _meta_run(monkeypatch, tmp_path, gh,
                        failed=["All checks settled", "Meta checks"], recorded=[])
    assert len(llm.calls) == 1
    assert llm.calls[0][0] == "ci-fix"


def test_char_meta_unattributed_log_still_runs_cifix(monkeypatch, tmp_path):
    gh = MetaLogGh(logs={"9001": META_BODY_LOG})
    gh.checks = [META_CHECKS_ROW]
    _r, llm = _meta_run(monkeypatch, tmp_path, gh,
                        failed=["All checks settled", "Meta checks"],
                        recorded=_PROSE_RECORDED)
    assert len(llm.calls) == 1
    assert llm.calls[0][0] == "ci-fix"


def test_char_meta_missing_log_still_runs_cifix(monkeypatch, tmp_path):
    gh = MetaLogGh(logs={})
    gh.checks = [META_CHECKS_ROW]
    _r, llm = _meta_run(monkeypatch, tmp_path, gh,
                        failed=["All checks settled", "Meta checks"],
                        recorded=_PROSE_RECORDED)
    assert len(llm.calls) == 1
    assert llm.calls[0][0] == "ci-fix"


def test_char_meta_with_other_actionable_red_still_runs_cifix(monkeypatch, tmp_path):
    gh = MetaLogGh(logs={"9001": META_PROSE_LOG})
    gh.checks = [META_CHECKS_ROW,
                 {"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/901/job/9011"}]
    _r, llm = _meta_run(monkeypatch, tmp_path, gh,
                        failed=["Meta checks", "PHPUnit"], recorded=_PROSE_RECORDED)
    assert len(llm.calls) == 1
    assert llm.calls[0][0] == "ci-fix"


def test_meta_prose_failure_recorded_skips_cifix_and_names_check(monkeypatch, tmp_path):
    """PR #3022: a recorded check-prose-since failure spends no ci-fix attempt, no probe."""
    gh = MetaLogGh(logs={"9001": META_PROSE_LOG})
    gh.checks = [META_CHECKS_ROW]
    r, llm = _meta_run(monkeypatch, tmp_path, gh,
                       failed=["All checks settled", "Meta checks"],
                       recorded=_PROSE_RECORDED)
    assert len(llm.calls) == 0
    assert gh.reruns == []
    assert r.watched == []
    assert r.out[1].exit_code == 8
    assert r.out[1].failed == ["All checks settled", "Meta checks"]
    assert _has(r.lines, "phase7 ci-fix: skipped - Meta checks red on check-prose-since")
    assert gh.comments[0][1] == cifix.SURVIVOR_TITLE
    assert "check-prose-since" in _trail_text(gh)
    assert "Meta checks" in _trail_text(gh)


# The probe-guard tests below run with the rest of tools/postplan-harness/tests/test_cifix_ship.py
# and tests/test_cifix.py: pytest -q tests/test_cifix_ship.py tests/test_cifix.py
def test_cifix_probe_skipped_with_update_baselines_label(monkeypatch, tmp_path):
    """The label still on the PR with no e2e run means no regen reached its removal step.
    Rerunning the failed jobs would fight the label, so the probe stands down."""
    gh = RerunGh()
    gh.fresh_labels = ["update-baselines"]
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"], commit=("",))
    assert gh.reruns == []
    assert _has(r.lines, "rerun probe skipped: reason=update-baselines-label")
    assert not _has(r.lines, "phase7 ci-fix rerun probe: outcome=")
    assert len(llm.calls) == 1, "the skip must not fall through to another fix attempt"
    assert gh.label_calls == [], "no regen run exists, so the guard must not touch the label"


def test_cifix_probe_skipped_when_e2e_run_active(monkeypatch, tmp_path):
    gh = RerunGh()
    gh.e2e_runs = [{"databaseId": 5, "status": "in_progress", "conclusion": None,
                    "event": "pull_request", "createdAt": "2026-10-08T00:00:00Z"}]
    gh.checks = [{"name": "PHPUnit", "state": "FAILURE",
                  "link": "https://github.com/a/b/actions/runs/777/job/7779"}]
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=["PHPUnit"], commit=("",))
    assert gh.reruns == []
    assert _has(r.lines, "rerun probe skipped: reason=e2e-run-active")
    assert len(llm.calls) == 1


# ---------------------------------------------------------------------------
# Phase 2: redacted denial text, distinct commit-time and push-time tags
# ---------------------------------------------------------------------------

_ALNUM36 = "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"   # same literal test_blocked_cause.py uses


def test_push_denial_text_in_log_and_trail(monkeypatch, tmp_path):
    git = CiFixGit(push_errors=[HarnessError(
        "local-gate", "git push: To github.com:a/b.git",
        output="remote: ok\nerror: failed to push some refs\n"
               "pre-push-adr-hook: ADR required for bin/foo\n")])
    gh = CiFixGh()
    r = _run(monkeypatch, tmp_path, git, gh, ScriptedLlm(), failed=["PHPUnit"])
    assert any("push-time denial:" in ln and "ADR required for bin/foo" in ln
               for ln in r.lines)
    trail = _trail_text(gh)
    assert "(push-time)" in trail
    assert "ADR required for bin/foo" in trail


def test_commit_and_push_tags_differ(monkeypatch, tmp_path):
    gh1 = CiFixGh()
    r1 = _run(monkeypatch, tmp_path, CiFixGit(), gh1, ScriptedLlm(), failed=["PHPUnit"],
              commit=(HarnessError("local-gate", "x", output="pre-commit-hook: stale doc"),))
    assert _has(r1.lines, "stage=commit")
    assert not _has(r1.lines, "stage=push")
    assert "(commit-time)" in _trail_text(gh1)
    assert "push-time" not in _trail_text(gh1)

    gh2 = CiFixGh()
    git2 = CiFixGit(push_errors=[HarnessError("local-gate", "git push: pre-push-adr-hook: ADR")])
    r2 = _run(monkeypatch, tmp_path, git2, gh2, ScriptedLlm(), failed=["PHPUnit"])
    assert _has(r2.lines, "stage=push")
    assert "(push-time)" in _trail_text(gh2)
    assert "commit-time" not in _trail_text(gh2)


def test_credential_in_push_output_never_reaches_log_or_trail(monkeypatch, tmp_path):
    token = f"ghs_{_ALNUM36}"
    git = CiFixGit(push_errors=[HarnessError(
        "local-gate", "git push: denied",
        output=f"fatal: https://x-access-token:{token}@github.com/a/b.git\n"
               "pre-push-adr-hook: ADR required\n")])
    gh = CiFixGh()
    r = _run(monkeypatch, tmp_path, git, gh, ScriptedLlm(), failed=["PHPUnit"])
    assert _has(r.lines, "push-time denial:")
    assert not any(_ALNUM36 in ln for ln in r.lines)
    assert gh.comments
    assert not any(_ALNUM36 in body for _pr, _t, body in gh.comments)


def test_llm_stage_error_does_not_claim_local_commit(monkeypatch, tmp_path):
    def boom(kw):
        raise HarnessError("llm-timeout", "t")

    git = CiFixGit()
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), ScriptedLlm([boom]), failed=["PHPUnit"])
    assert _has(r.lines, "stage=llm")
    assert not _has(r.lines, "ci-fix commit is LOCAL")
    assert git.pushes == 0


# ---------------------------------------------------------------------------
# Phase 3: cifix_ship helpers
# ---------------------------------------------------------------------------

from harness import cifix_ship  # noqa: E402

_BODY = ("## Summary\n\nOld summary paragraph.\n\n"
         "**no-adr:** tooling only\n\n"
         "## Manual Testing\n\n- [ ] Check the page renders\n")


def test_judge_refuses_no_adr_comment_conversion():
    proposed = _BODY.replace("**no-adr:** tooling only", "<!-- no-adr: tooling only -->")
    v = cifix_ship.judge_proposal(_BODY, proposed)
    assert v.action == "refuse"
    assert "waiver" in v.reason


def test_judge_refuses_post_merge_recipe_ok_addition():
    proposed = _BODY.replace("Old summary paragraph.",
                             "Old summary paragraph.\n\n<!-- post-merge-recipe-ok -->")
    v = cifix_ship.judge_proposal(_BODY, proposed)
    assert v.action == "refuse"
    assert "waiver" in v.reason


def test_judge_refuses_manual_testing_sentinel():
    proposed = _BODY.replace("- [ ] Check the page renders",
                             "No manual testing needed.")
    v = cifix_ship.judge_proposal(_BODY, proposed)
    assert v.action == "refuse"
    assert v.reason == "## Manual Testing change"


def test_judge_refuses_manual_testing_heading_removal():
    proposed = _BODY.split("## Manual Testing")[0].rstrip() + "\n"
    v = cifix_ship.judge_proposal(_BODY, proposed)
    assert v.action == "refuse"
    assert v.reason == "## Manual Testing change"


_GATE_STATE_BODY = (_BODY + "\n<!-- gate-backtest:begin -->\n<!-- gate-backtest-state: HELD -->\n"
                    "<!-- gate-backtest:end -->\n")


@pytest.mark.parametrize("edit", [
    pytest.param(("gate-backtest-state: HELD", "gate-backtest-state: CLEARED"), id="flip-state"),
    pytest.param(("<!-- gate-backtest:begin -->\n", ""), id="drop-begin"),
])
def test_judge_refuses_hidden_comment_change_in_manual_testing(edit):
    proposed = _GATE_STATE_BODY.replace(*edit)
    v = cifix_ship.judge_proposal(_GATE_STATE_BODY, proposed)
    assert v.action == "refuse"
    assert v.reason == "HTML comment change"


_FENCED_BODY = ("## Summary\n\nOld summary paragraph.\n\n"
                "## Manual Testing\n\n- [x] **Row 1** — first\n\n"
                "```text\n## rerun\n```\n\n- [ ] **Row 2** — second\n")


def test_judge_refuses_tick_after_fenced_heading():
    # A fenced `## rerun` line must not end the protected span: ticking Row 2
    # would turn the gate verdict from HELD to CLEARED.
    proposed = _FENCED_BODY.replace("- [ ] **Row 2**", "- [x] **Row 2**")
    v = cifix_ship.judge_proposal(_FENCED_BODY, proposed)
    assert v.action == "refuse"
    assert v.reason == "## Manual Testing change"


def test_judge_refuses_tick_in_second_manual_testing_section():
    current = (_BODY + "\n## Notes\n\nText.\n\n"
               "## Manual Testing\n\n- [ ] **Row 9** — later\n")
    proposed = current.replace("- [ ] **Row 9**", "- [x] **Row 9**")
    v = cifix_ship.judge_proposal(current, proposed)
    assert v.action == "refuse"
    assert v.reason == "## Manual Testing change"


def test_judge_applies_benign_summary_edit():
    proposed = _BODY.replace("Old summary paragraph.", "New, clearer summary paragraph.")
    v = cifix_ship.judge_proposal(_BODY, proposed)
    assert v.action == "apply"
    assert v.body == proposed


def test_judge_absent_and_noop():
    assert cifix_ship.judge_proposal(_BODY, None).action == "absent"
    assert cifix_ship.judge_proposal(_BODY, "\n  " + _BODY + "\n\n").action == "noop"


# The block sits under a heading after Manual Testing, so the Manual Testing check
# cannot be what refuses a change to it.
_BLOCK = ("<!-- plan-checks:begin -->\n```text\nplan-checks v1 payload-one\n```\n"
          "<!-- plan-checks:end -->")
_LATER = _BODY + "\n## Plan checks\n\n"
_BLOCK_BODY = _LATER + _BLOCK + "\n"


@pytest.mark.parametrize("current,proposed", [
    (_BLOCK_BODY, _BLOCK_BODY.replace("payload-one", "payload-two")),
    (_BLOCK_BODY, _LATER),
    (_LATER, _BLOCK_BODY),
    (_BLOCK_BODY, _BLOCK_BODY + "\n" + _BLOCK + "\n"),
    (_BLOCK_BODY, _BLOCK_BODY + "\n<!-- plan-checks:end -->\n"),
    (_LATER + "<!-- plan-checks:begin -->\npayload-one\n<!-- plan-checks:begin -->\n",
     _LATER + "<!-- plan-checks:begin -->\npayload-two\n<!-- plan-checks:begin -->\n"),
    (_LATER + "<!-- plan-checks:begin -->\npayload-one\n",
     _LATER + "<!-- plan-checks:begin -->\npayload-two\n"),
], ids=["changed", "removed", "added", "second-block", "stray-end", "malformed-doubled",
        "malformed-unclosed"])
def test_judge_refuses_plan_checks_change(current, proposed):
    v = cifix_ship.judge_proposal(current, proposed)
    assert (v.action, v.reason) == ("refuse", "plan-checks block change")


_RENAMED = _BLOCK_BODY.replace("payload-one", "payload-two")
_WAIVER = "\n<!-- no" "-adr: x -->\n"
_OUTCOME = (f"\n{cifix_ship.classify.OUTCOME_LINE_BEGIN}\nall of it\n"
            f"{cifix_ship.classify.OUTCOME_LINE_END}\n")


@pytest.mark.parametrize("current,proposed,reason", [
    (_BLOCK_BODY, _RENAMED + _WAIVER, "waiver change"),
    (_BLOCK_BODY + _OUTCOME, _RENAMED + _OUTCOME.replace("all", "none"), "outcome line change"),
    (_BLOCK_BODY, " \n", "empty or oversize"),
    (_BLOCK_BODY, cifix_ship._OVERSIZE, "empty or oversize"),
    (_BODY, cifix_ship._OVERSIZE, "empty or oversize"),
], ids=["waiver", "outcome", "empty", "oversize", "oversize-no-block"])
def test_judge_flags_a_changed_block_behind_another_reason(current, proposed, reason):
    v = cifix_ship.judge_proposal(current, proposed)
    assert (v.action, v.plan_checks_changed) == ("refuse", True)
    assert reason in v.reason


@pytest.mark.parametrize("current,proposed", [
    (_BLOCK_BODY, _BLOCK_BODY + _WAIVER),
    (_BODY, " \n"),
    (_BLOCK_BODY, _BLOCK_BODY),
    (_BLOCK_BODY, None),
    (_BLOCK_BODY, _BLOCK_BODY.replace("Old summary", "New summary")),
], ids=["waiver-only", "empty-no-block", "noop", "absent", "apply"])
def test_judge_leaves_the_flag_off_when_the_block_is_unchanged(current, proposed):
    assert cifix_ship.judge_proposal(current, proposed).plan_checks_changed is False


def test_judge_refuses_a_block_change_the_signature_hides():
    v = cifix_ship.judge_proposal(_BLOCK_BODY, _RENAMED, signature=lambda body: "same")
    assert (v.action, v.reason, v.plan_checks_changed) == (
        "refuse", cifix_ship.PLAN_CHECKS_REFUSAL, True)


def test_judge_applies_edit_outside_unchanged_plan_checks_block():
    proposed = _BLOCK_BODY.replace("Old summary paragraph.", "New summary paragraph.")
    v = cifix_ship.judge_proposal(_BLOCK_BODY, proposed)
    assert (v.action, v.body) == ("apply", proposed)


def test_judge_ignores_plan_checks_line_endings():
    # A live GitHub body can be CRLF; the proposal file is read back as LF.
    lf = "## Summary\n\nOld summary paragraph.\n\n" + _BLOCK + "\n"
    proposed = lf.replace("Old summary paragraph.", "New summary paragraph.")
    assert cifix_ship.judge_proposal(lf.replace("\n", "\r\n"), proposed).action == "apply"


def _cp(rc, out):
    return SimpleNamespace(returncode=rc, stdout=out, stderr="")


def _fake_run_git(outputs):
    seq = list(outputs)
    return lambda args, cwd: seq.pop(0)


def test_master_dep_files_changed_true_and_false():
    base = _cp(0, "c" * 40 + "\n")
    assert cifix_ship.master_dep_files_changed(
        "/wt", run_git=_fake_run_git([base, _cp(0, "ibl5/bun.lock\n")])) is True
    assert cifix_ship.master_dep_files_changed(
        "/wt", run_git=_fake_run_git([base, _cp(0, "")])) is False
    assert cifix_ship.master_dep_files_changed(
        "/wt", run_git=_fake_run_git([base, _cp(128, "ibl5/bun.lock\n")])) is False
    assert cifix_ship.master_dep_files_changed(
        "/wt", run_git=_fake_run_git([_cp(128, "")])) is False
    assert cifix_ship.master_dep_files_changed(None) is False


def _meta(run_id, state):
    return {"name": "Meta checks", "state": state,
            "link": f"https://github.com/a/b/actions/runs/{run_id}/job/{run_id}9"}


def _poller(polls):
    seq = list(polls)
    calls = []

    def fn():
        calls.append(1)
        return seq.pop(0) if len(seq) > 1 else seq[0]
    return fn, calls


def test_wait_ignores_pre_edit_red_and_cancelled():
    fn, calls = _poller([[_meta(100, "FAILURE")], [_meta(101, "CANCELLED")],
                         [_meta(100, "FAILURE"), _meta(102, "SUCCESS")]])
    got = cifix_ship.wait_for_fresh_meta_run(fn, "100", deadline=time.time() + 3600,
                                             sleep=lambda s: None)
    assert got == "green"
    assert len(calls) == 3


def test_wait_indeterminate_on_deadline():
    clock = [1000.0]

    def sleep(s):
        clock[0] += s

    fn, _ = _poller([[_meta(101, "CANCELLED")]])
    got = cifix_ship.wait_for_fresh_meta_run(fn, "100", deadline=1100.0, sleep=sleep,
                                             now=lambda: clock[0])
    assert got == "indeterminate"


# ---------------------------------------------------------------------------
# Phase 4: stale-base catch-up on the Phase 7 push
# ---------------------------------------------------------------------------

_STALE = "pre-push-adr-hook: branch does not contain origin/master"


def test_stale_base_push_catches_up_and_rewatches_new_head(monkeypatch, tmp_path):
    git = CiFixGit(head_shas=["b" * 40, "c" * 40], push_errors=[
        HarnessError("local-gate", f"git push: {_STALE}", output=_STALE + "\n")])
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), ScriptedLlm(), failed=["PHPUnit"],
             rewatch=[CiOutcome(0, [], "green")])
    assert (git.fetches, git.rebases, git.proofs) == (1, 1, 1)
    assert git.push_calls == ["push", "push"]
    assert r.watched == ["c" * 40]
    assert r.res.ci_head == "c" * 40
    assert _has(r.lines, "caught up to origin/master")
    assert _has(r.lines, "outcome=fixed")


def test_non_stale_base_push_denial_stops_without_catchup(monkeypatch, tmp_path):
    git = CiFixGit(push_errors=[HarnessError(
        "local-gate", "git push: pre-push-adr-hook: ADR required",
        output="pre-push-adr-hook: ADR required\n")])
    gh, llm = CiFixGh(), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"])
    assert (git.fetches, git.rebases) == (0, 0)
    assert len(llm.calls) == 1
    assert any("push-time denial" in ln and "ADR required" in ln for ln in r.lines)
    assert "(push-time)" in _trail_text(gh)
    assert "ADR required" in _trail_text(gh)


def test_catchup_rebase_conflict_stops_with_push_stage(monkeypatch, tmp_path):
    git = CiFixGit(push_errors=[
        HarnessError("local-gate", f"git push: {_STALE}", output=_STALE + "\n")])
    git.rebase_error = HarnessError(
        "rebase-conflict", "CONFLICT (content): ibl5/x.php",
        output="CONFLICT (content): Merge conflict in ibl5/x.php\n")
    gh = CiFixGh()
    r = _run(monkeypatch, tmp_path, git, gh, ScriptedLlm(), failed=["PHPUnit"])
    assert _has(r.lines, "stage=push")
    assert _has(r.lines, "outcome=error:rebase-conflict")
    assert "ibl5/x.php" in _trail_text(gh)
    assert r.watched == []


def test_catchup_push_with_no_budget_left_skips_rewatch(monkeypatch, tmp_path):
    clock = [time.time()]
    monkeypatch.setattr(runner, "time",
                        SimpleNamespace(time=lambda: clock[0], sleep=lambda s: None))

    class SlowPushGit(CiFixGit):
        def push(self):
            out = super().push()
            clock[0] += runner._CI_FIX_WALL_BUDGET_SECS
            return out

    git = SlowPushGit(head_shas=["b" * 40])
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), ScriptedLlm(), failed=["PHPUnit"],
             rewatch=[CiOutcome(0, [], "green")])
    assert r.watched == []
    assert r.res.ci_head == "b" * 40
    assert _has(r.lines, "outcome=pushed-unwatched")


# ---------------------------------------------------------------------------
# Phase 5: one-shot bun-audit catch-up before an Opus attempt
# ---------------------------------------------------------------------------

_BUN = "JS Dependency Audit (bun)"


def _dep_changed(monkeypatch, changed):
    monkeypatch.setattr(runner.cifix_ship, "master_dep_files_changed",
                        lambda worktree, **kw: changed)


def test_bun_audit_master_changed_catches_up_before_llm(monkeypatch, tmp_path):
    _dep_changed(monkeypatch, True)
    git, llm = CiFixGit(head_shas=["a" * 40, "c" * 40]), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), llm, failed=[_BUN],
             rewatch=[CiOutcome(0, [], "green")])
    assert llm.calls == []
    assert git.rebases == 1
    assert git.push_calls == ["push"]
    assert r.watched == ["c" * 40]
    assert r.res.ci_head == "c" * 40


def test_bun_audit_master_unchanged_no_catchup(monkeypatch, tmp_path):
    _dep_changed(monkeypatch, False)
    git, llm = CiFixGit(head_shas=["b" * 40]), ScriptedLlm()
    r = _run(monkeypatch, tmp_path, git, CiFixGh(), llm, failed=[_BUN],
             rewatch=[CiOutcome(0, [], "green")])
    assert git.rebases == 0
    assert len(llm.calls) == 1
    assert _has(r.lines, "no catch-up")


def test_bun_audit_catchup_once_per_run(monkeypatch, tmp_path):
    _dep_changed(monkeypatch, True)
    git, llm = CiFixGit(head_shas=["a" * 40, "c" * 40]), ScriptedLlm()
    red = CiOutcome(8, [_BUN], "red")
    _run(monkeypatch, tmp_path, git, CiFixGh(), llm, failed=[_BUN],
         commit=("d" * 40, "e" * 40, "f" * 40), rewatch=[red, red, red])
    assert git.rebases == 1
    assert len(llm.calls) >= 2


def test_bun_audit_budget_exhausted_no_catchup(monkeypatch, tmp_path):
    _dep_changed(monkeypatch, True)
    git, llm = CiFixGit(), ScriptedLlm()
    _run(monkeypatch, tmp_path, git, CiFixGh(), llm, failed=[_BUN],
         run_started=time.time() - runner._CI_FIX_WALL_BUDGET_SECS)
    assert git.fetches == 0
    assert llm.calls == []


# ---------------------------------------------------------------------------
# Phase 6: ci_fix_prompt
# ---------------------------------------------------------------------------

from harness import cifix, fidelity  # noqa: E402


def _prompt(**kw):
    return cifix.ci_fix_prompt(4242, 1, ["PHPUnit"], {}, "/tmp/d.patch", [], **kw)


def test_prompt_drops_master_green_claim():
    p = _prompt()
    assert "Master is green" not in p
    assert "infrastructure failure" in p


def test_prompt_dep_advisory_guidance_only_when_flagged():
    on = _prompt(dep_advisory=True)
    assert "overrides" in on
    assert "never FLAKY" in on
    assert "overrides" not in _prompt(dep_advisory=False)


def test_prompt_names_proposal_path():
    path = "/tmp/x/proposed-pr-body.md"
    on = _prompt(proposal_path=path)
    assert path in on
    assert "do NOT run gh pr edit" in on
    off = _prompt()
    assert path not in off
    assert "do NOT run gh pr edit" not in off


# ---------------------------------------------------------------------------
# Phase 7: ci-fix-only gh pr edit deny, harness-applied body proposals
# ---------------------------------------------------------------------------

_META = "Meta checks"


def _write_proposal(text):
    def effect(kw):
        with open(os.path.join(kw["add_dirs"][0], cifix_ship.PROPOSAL_FILENAME), "w") as fh:
            fh.write(text)
    return effect


def test_ci_fix_denied_tools_add_gh_pr_edit_only_for_cifix(monkeypatch, tmp_path):
    assert "Bash(gh pr edit:*)" in cifix.CI_FIX_DENIED_TOOLS
    assert "Bash(gh pr edit:*)" not in fidelity.REMEDIATION_DENIED_TOOLS
    llm = ScriptedLlm()
    _run(monkeypatch, tmp_path, CiFixGit(head_shas=["b" * 40]), CiFixGh(), llm,
         failed=["PHPUnit"], rewatch=[CiOutcome(0, [], "green")])
    assert "Bash(gh pr edit:*)" in llm.calls[0][2]["denied_tools"]


def test_benign_body_proposal_applied_once_and_waits_fresh_meta_run(monkeypatch, tmp_path):
    md_line = ("**Merge danger:** Door: two-way · Blast radius: localized · "
               "Why: mechanical: no one-way trigger in the realized diff")
    body = _BODY + "\n" + md_line + "\n"
    proposed = body.replace("Old summary paragraph.", "New, clearer summary paragraph.")
    gh = CiFixGh(body=body)
    gh.checks = [[_meta(100, "FAILURE")],    # failed-job log refs
                 [_meta(100, "FAILURE")],    # baseline before the edit
                 [_meta(100, "FAILURE")],    # poll 1: only the pre-edit run
                 [_meta(101, "SUCCESS")]]    # poll 2: the run the edit fired
    git = CiFixGit()
    r = _run(monkeypatch, tmp_path, git, gh, ScriptedLlm([_write_proposal(proposed)]),
             failed=[_META], commit=("",))
    sha, outcome = r.out
    assert len(gh.body_edits) == 1
    # the applied body is the proposal with the Merge danger floor re-applied to its line
    applied = gh.body_edits[0][1]
    assert applied.startswith(proposed.rstrip("\n"))
    assert merge_danger.classify_body(applied) == "TWO-WAY"
    assert outcome.exit_code == 0
    assert sha != runner.BODY_ONLY_SHA
    assert r.res.ci_head != runner.BODY_ONLY_SHA
    assert git.pushes == 0
    assert _has(r.lines, "outcome=body-fixed")


def test_body_baseline_is_newest_meta_run_when_older_entry_listed_last(monkeypatch, tmp_path):
    proposed = _BODY.replace("Old summary paragraph.", "New, clearer summary paragraph.")
    gh = CiFixGh(body=_BODY)
    stale_order = [_meta(105, "FAILURE"), _meta(100, "FAILURE")]   # older run listed last
    gh.checks = [[_meta(105, "FAILURE")],    # failed-job log refs
                 stale_order,                # baseline before the edit
                 stale_order,                # poll 1: only pre-edit runs
                 [_meta(106, "SUCCESS")]]    # poll 2: the run the edit fired
    seen = []
    real_wait = cifix_ship.wait_for_fresh_meta_run

    def spy(checks_fn, baseline, **kw):
        seen.append(baseline)
        return real_wait(checks_fn, baseline, **kw)

    monkeypatch.setattr(cifix_ship, "wait_for_fresh_meta_run", spy)
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, ScriptedLlm([_write_proposal(proposed)]),
             failed=[_META], commit=("",))
    assert seen == ["105"]
    assert r.out[1].exit_code == 0
    assert _has(r.lines, "outcome=body-fixed")


@pytest.mark.parametrize("proposed, reason", [
    (_BODY.replace("**no-adr:** tooling only", "<!-- no-adr: tooling only -->"),
     "refused (waiver change"),
    (_BODY.replace("- [ ] Check the page renders", "No manual testing needed."),
     "refused (## Manual Testing change"),
])
def test_waiver_body_proposal_refused_never_edits(monkeypatch, tmp_path, proposed, reason):
    gh = CiFixGh(body=_BODY)
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh,
             ScriptedLlm([_write_proposal(proposed)]), failed=[_META], commit=("",))
    assert gh.body_edits == []
    assert _has(r.lines, reason)


# ---------------------------------------------------------------------------
# Phase 8: refused proposals quoted in the survivor comment
# ---------------------------------------------------------------------------

def test_refused_proposal_quoted_redacted_bounded_in_survivor_comment(monkeypatch, tmp_path):
    token = f"ghp_{_ALNUM36}"
    proposed = (_BODY + "\n<!-- no-adr: x -->\n\n"
                f"remote https://x-access-token:{token}@github.com/a/b.git\n"
                + "padding line\n" * 500)
    assert len(proposed) > 5000
    gh = CiFixGh(body=_BODY)
    red = CiOutcome(8, [_META], "red")
    _run(monkeypatch, tmp_path, CiFixGit(), gh, ScriptedLlm([_write_proposal(proposed)]),
         failed=[_META], commit=("b" * 40, "c" * 40, "d" * 40), rewatch=[red, red, red])
    body = gh.comments[-1][2]
    assert "Proposed PR body (refused" in body
    assert "waiver change" in body
    assert "~~~" in body
    assert "(truncated)" in body
    assert _ALNUM36 not in body
    assert len(body) < len(proposed)


def test_survivor_comment_without_refusals_unchanged():
    s, trail = ["PHPUnit"], ["attempt 1: still-red"]
    plain = cifix.survivor_comment(s, trail, False)
    assert plain == cifix.survivor_comment(s, trail, False, refused=())
    assert "Proposed PR body" not in plain


# ---------------------------------------------------------------------------
# Characterization: stale-red and merged-probe behavior that must not change
# ---------------------------------------------------------------------------

def test_slow_watch_red_runs_cifix_without_regrace(monkeypatch, tmp_path):
    """A red recorded by a 600 s watch with no newer run pending is real: one check
    snapshot, no wait, one ci-fix call."""
    waits: list = []
    monkeypatch.setattr(runner, "_stale_red_wait", waits.append)
    path = runner.ciwatch.outcome_path(str(tmp_path), "a" * 40)
    with open(path, "w") as fh:
        json.dump({"sha": "a" * 40, "status": "failure",
                   "failed_checks": ["PHPUnit"], "evidence": "seeded",
                   "started": 0.0, "finished": 600.0}, fh)
    snap_calls: list = []
    monkeypatch.setattr(runner.ciwatch, "snapshot_checks",
                        lambda *a, **kw: snap_calls.append(a) or [])
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), CiFixGh(), llm,
             failed=["PHPUnit"], commit=("b" * 40,),
             rewatch=(CiOutcome(0, [], "green"),))
    assert len(llm.calls) == 1
    assert len(snap_calls) == 1
    assert waits == []
    assert r.out[1].exit_code == 0


def test_gh_without_merged_probe_runs_cifix_and_commits(monkeypatch, tmp_path):
    """A gh adapter with no merged_pr probe keeps today's flow."""
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), CiFixGh(), llm,
             failed=["PHPUnit"], commit=("b" * 40,),
             rewatch=(CiOutcome(0, [], "green"),))
    assert len(llm.calls) == 1
    assert r.out[0] == "b" * 40
    assert r.out[1].exit_code == 0


# ---------------------------------------------------------------------------
# Merged-state probe: stop before and after the ci-fix LLM call
# ---------------------------------------------------------------------------

class MergedGh(CiFixGh):
    """CiFixGh with a scripted merged_pr probe. `merged` is a dict, None, or an exception
    to raise. `script` (a list) overrides it per call, the last entry repeating."""

    def __init__(self, merged=None, script=None, **kw):
        super().__init__(**kw)
        self.merged = merged
        self.script = list(script) if script is not None else None
        self.probes = 0

    def merged_pr(self):
        self.probes += 1
        val = self.merged
        if self.script is not None:
            val = self.script[min(self.probes, len(self.script)) - 1]
        if isinstance(val, BaseException):
            raise val
        return val


_FIX_ARGS = dict(failed=["PHPUnit"], commit=("b" * 40,),
                 rewatch=(CiOutcome(0, [], "green"),))


def test_merged_before_attempt_raises_without_llm_call(monkeypatch, tmp_path):
    llm = ScriptedLlm()
    with pytest.raises(HarnessError) as ei:
        _run(monkeypatch, tmp_path, CiFixGit(),
             MergedGh(merged={"number": 4242, "url": "u"}), llm, **_FIX_ARGS)
    assert ei.value.kind == "pr-merged-mid-fix"
    assert ei.value.merged["number"] == 4242
    assert llm.calls == []
    assert not (tmp_path / "ci-fix-1").exists()


def test_merged_probe_error_keeps_cifix(monkeypatch, tmp_path):
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(),
             MergedGh(merged=RuntimeError("gh down")), llm, **_FIX_ARGS)
    assert len(llm.calls) == 1
    assert r.out[1].exit_code == 0


def test_merged_other_pr_number_keeps_cifix(monkeypatch, tmp_path):
    llm = ScriptedLlm()
    _run(monkeypatch, tmp_path, CiFixGit(), MergedGh(merged={"number": 999, "url": "u"}),
         llm, **_FIX_ARGS)
    assert len(llm.calls) == 1


def test_merged_number_unparseable_keeps_cifix(monkeypatch, tmp_path):
    llm = ScriptedLlm()
    _run(monkeypatch, tmp_path, CiFixGit(), MergedGh(merged={"number": "abc"}),
         llm, **_FIX_ARGS)
    assert len(llm.calls) == 1


def test_merged_during_llm_call_skips_commit(monkeypatch, tmp_path):
    gh = MergedGh(merged=None)
    llm = ScriptedLlm(side_effects=[
        lambda kw: setattr(gh, "merged", {"number": 4242, "url": "u"})])
    git = CiFixGit()
    with pytest.raises(HarnessError) as ei:
        _run(monkeypatch, tmp_path, git, gh, llm, failed=["PHPUnit"],
             commit=(AssertionError("commit ran after merge"),),
             rewatch=(CiOutcome(0, [], "green"),))
    assert ei.value.kind == "pr-merged-mid-fix"
    assert "during" in ei.value.merged["why"]
    assert len(llm.calls) == 1
    assert gh.probes == 2
    assert git.pushes == 0


def test_merged_probe_error_after_llm_keeps_commit(monkeypatch, tmp_path):
    gh = MergedGh(merged=None)
    llm = ScriptedLlm(side_effects=[
        lambda kw: setattr(gh, "merged", RuntimeError("gh down"))])
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, **_FIX_ARGS)
    assert len(llm.calls) == 1
    assert r.out[0] == "b" * 40
    assert gh.probes == 2


def test_merged_after_llm_other_pr_keeps_commit(monkeypatch, tmp_path):
    gh = MergedGh(merged=None)
    llm = ScriptedLlm(side_effects=[
        lambda kw: setattr(gh, "merged", {"number": 999, "url": "u"})])
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, **_FIX_ARGS)
    assert r.out[0] == "b" * 40


# ---------------------------------------------------------------------------
# Stale-red grace re-probe: a red from a seconds-long watch may be superseded
# ---------------------------------------------------------------------------

def _seed_watch(tmp_path, took):
    path = runner.ciwatch.outcome_path(str(tmp_path), "a" * 40)
    with open(path, "w") as fh:
        json.dump({"sha": "a" * 40, "status": "failure",
                   "failed_checks": ["PHPUnit"], "evidence": "seeded",
                   "started": 1000.0, "finished": 1000.0 + took}, fh)


def _regrace(monkeypatch, tmp_path, took, rows, **run_kw):
    """Seed a watch of `took` seconds, script the re-probe snapshot, and drive the loop.
    Returns (result, llm, waits, snapshot_call_count)."""
    _seed_watch(tmp_path, took)
    waits: list = []
    snaps: list = []
    monkeypatch.setattr(runner, "_stale_red_wait", waits.append)
    monkeypatch.setattr(runner.ciwatch, "snapshot_checks",
                        lambda *a, **kw: snaps.append(a) or rows)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), CiFixGh(), llm,
             failed=["PHPUnit"], commit=("b" * 40,),
             rewatch=(CiOutcome(0, [], "green"),), **run_kw)
    return r, llm, waits, len(snaps)


def test_fast_watch_regrace_green_skips_cifix(monkeypatch, tmp_path):
    rows = [{"name": "E2E Tests", "state": "SUCCESS", "bucket": "pass"},
            {"name": "Visual Regression", "state": "SKIPPED", "bucket": "skipping"}]
    r, llm, waits, _n = _regrace(monkeypatch, tmp_path, 2, rows)
    assert llm.calls == []
    assert r.out[1].exit_code == 0
    assert waits == [runner._STALE_RED_GRACE_SECS]


def test_fast_watch_regrace_still_red_runs_cifix(monkeypatch, tmp_path):
    rows = [{"name": "PHPUnit", "state": "FAILURE", "bucket": "fail"}]
    r, llm, _waits, _n = _regrace(monkeypatch, tmp_path, 2, rows)
    assert len(llm.calls) == 1


def test_fast_watch_regrace_pending_rewatches_green(monkeypatch, tmp_path):
    rows = [{"name": "E2E Tests", "state": "IN_PROGRESS", "bucket": "pending"}]
    r, llm, _waits, _n = _regrace(monkeypatch, tmp_path, 2, rows,
                                  live_watch=CiOutcome(0, [], "fresh green"))
    assert llm.calls == []
    assert r.out[1].exit_code == 0
    assert r.live_last == ["phase7: watching CI for aaaaaaaa (gh pr checks --watch)…"]


def test_fast_watch_regrace_pending_indeterminate_keeps_red(monkeypatch, tmp_path):
    rows = [{"name": "E2E Tests", "state": "IN_PROGRESS", "bucket": "pending"}]
    r, llm, _waits, _n = _regrace(monkeypatch, tmp_path, 2, rows)
    assert len(llm.calls) == 1


def test_fast_watch_snapshot_unavailable_runs_cifix(monkeypatch, tmp_path):
    r, llm, waits, _n = _regrace(monkeypatch, tmp_path, 2, None)
    assert len(llm.calls) == 1
    assert len(waits) == 1


def test_slow_watch_settled_red_snapshots_without_wait(monkeypatch, tmp_path):
    r, llm, waits, n_snaps = _regrace(monkeypatch, tmp_path,
                                      took=runner._STALE_RED_FAST_WATCH_SECS,
                                      rows=[{"name": "PHPUnit", "bucket": "fail"}])
    assert waits == []
    assert n_snaps == 1
    assert len(llm.calls) == 1


def test_slow_watch_pending_resnapshot_rewatches_before_attempt(monkeypatch, tmp_path):
    r, llm, waits, _n = _regrace(monkeypatch, tmp_path, took=45,
                                 rows=[{"name": "PHPUnit", "bucket": "pending"}],
                                 live_watch=CiOutcome(0, [], "green"))
    assert llm.calls == []
    assert r.out[1].exit_code == 0
    assert waits == []


def test_regrace_skipped_when_budget_short(monkeypatch, tmp_path):
    started = time.time() - (runner._CI_FIX_WALL_BUDGET_SECS
                             - runner._CI_FIX_MIN_ITER_SECS
                             - runner._STALE_RED_GRACE_SECS + 60)
    r, llm, waits, _n = _regrace(monkeypatch, tmp_path, 2, [], run_started=started)
    assert waits == []
    assert len(llm.calls) == 1


# ---------------------------------------------------------------------------
# Restarted-check gate and in-progress log refetch before each ci-fix attempt
# ---------------------------------------------------------------------------

_LOG_ROW_LINK = "https://github.com/o/r/actions/runs/11/job/22"
_RUN_REFUSAL = "run 11 is still in progress; logs will be available when it is complete\n"
_JOB_REFUSAL = "job 22 is still in progress; logs will be available when it is complete\n"


class StateLogGh(CiFixGh):
    """CiFixGh with one check row in a named state and a scripted log fetch. `bodies`
    are written in turn (the last repeats); more than 50 fetches raises. job_log
    writes `job_body` and returns True, or returns False when `job_body` is None."""

    def __init__(self, *, state, bodies, name="PHPUnit", job_body=None):
        super().__init__()
        self.checks = [{"name": name, "state": state, "link": _LOG_ROW_LINK}]
        self.bodies = list(bodies)
        self.job_body = job_body
        self.log_calls: list[tuple] = []
        self.job_calls: list = []

    def run_log_failed(self, run_id, job_id, dest):
        self.log_calls.append((run_id, job_id))
        if len(self.log_calls) > 50:
            raise AssertionError("unbounded log refetch")
        body = self.bodies.pop(0) if len(self.bodies) > 1 else self.bodies[0]
        with open(dest, "w") as fh:
            fh.write(body)

    def job_log(self, job_id, dest):
        self.job_calls.append(job_id)
        if self.job_body is None:
            return False
        with open(dest, "w") as fh:
            fh.write(self.job_body)
        return True


def _state_run(monkeypatch, tmp_path, gh, *, failed=("PHPUnit",), snapshot=None,
               **run_kw):
    """Drive the loop with the grace wait recorded and, when given, a scripted check
    snapshot. Returns (result, llm, waits)."""
    waits: list = []
    monkeypatch.setattr(runner, "_stale_red_wait", waits.append)
    if snapshot is not None:
        monkeypatch.setattr(runner.ciwatch, "snapshot_checks",
                            lambda *a, **kw: snapshot)
    llm = ScriptedLlm()
    r = _run(monkeypatch, tmp_path, CiFixGit(), gh, llm, failed=list(failed),
             commit=("b" * 40,), rewatch=(CiOutcome(0, [], "green"),), **run_kw)
    return r, llm, waits


def test_cifix_run_in_progress_log_read_through_jobs_api(monkeypatch, tmp_path):
    gh = StateLogGh(
        state="FAILURE", bodies=[_RUN_REFUSAL],
        job_body="2026-11-29T10:00:00Z ##[group]Run vendor/bin/phpunit\n"
                 "2026-11-29T10:00:01Z ##[error]Process completed with exit code 1.\n")
    _r, llm, waits = _state_run(monkeypatch, tmp_path, gh)
    assert len(llm.calls) == 1
    assert waits == []
    found = list(tmp_path.rglob("PHPUnit.log"))
    assert len(found) == 1
    text = found[0].read_text()
    assert text.startswith("(raw jobs API log")
    assert "##[error]" in text
    assert "still in progress" not in text


def test_cifix_restarted_job_rereads_then_skips_without_llm(monkeypatch, tmp_path):
    gh = StateLogGh(
        state="IN_PROGRESS",
        bodies=["PHPUnit\tRun vendor/bin/phpunit\t2026-11-29T10:00:00.0000000Z boom\n"])
    _r, llm, waits = _state_run(
        monkeypatch, tmp_path, gh,
        snapshot=[{"name": "PHPUnit", "bucket": "pending"}],
        live_watch=CiOutcome(-1, [], "probe not scripted"))
    assert waits == [90]
    assert llm.calls == []
    assert gh.job_calls == []


def test_cifix_restarted_job_green_rederives_without_llm(monkeypatch, tmp_path):
    gh = StateLogGh(
        state="SUCCESS",
        bodies=["PHPUnit\tRun vendor/bin/phpunit\t2026-11-29T10:00:00.0000000Z boom\n"])
    r, llm, _waits = _state_run(
        monkeypatch, tmp_path, gh, snapshot=[{"name": "PHPUnit", "bucket": "pass"}])
    assert llm.calls == []
    assert r.out[1].exit_code == 0


@pytest.mark.parametrize("kind", ["job", "run"])
def test_cifix_in_progress_log_gives_up_without_llm(monkeypatch, tmp_path, kind):
    gh = StateLogGh(state="FAILURE",
                    bodies=[_JOB_REFUSAL if kind == "job" else _RUN_REFUSAL])
    _r, llm, waits = _state_run(monkeypatch, tmp_path, gh)
    if kind == "job":
        assert gh.job_calls == []
    assert waits == [30] * 10
    assert len(gh.log_calls) == 11
    assert llm.calls == []
    assert list(tmp_path.rglob("PHPUnit.log")) == []


_META_PROSE_PENDING_LOG = (
    "Meta checks\tRun bin/check-prose --since=origin/master\t"
    "2026-11-29T10:00:00.0000000Z ##[error]prose tell\n")


def _meta_res():
    res = RunResult(terminal=TerminalState.FAILED)
    res.meta_check_failures = [{"name": "check-prose-since"}]
    return res


def test_meta_skip_in_progress_body_refetches_and_skips(monkeypatch, tmp_path):
    gh = StateLogGh(
        state="FAILURE", name="Meta checks",
        bodies=["job 5 is still in progress; logs will be available when it is complete\n",
                _META_PROSE_PENDING_LOG])
    _r, llm, waits = _state_run(monkeypatch, tmp_path, gh, failed=["Meta checks"],
                                res=_meta_res())
    assert waits == [30]
    assert llm.calls == []
    assert len(gh.log_calls) == 2


def test_meta_skip_restarted_green_job_takes_no_skip_note(monkeypatch, tmp_path):
    gh = StateLogGh(state="SUCCESS", name="Meta checks",
                    bodies=[_META_PROSE_PENDING_LOG])
    r, llm, _waits = _state_run(
        monkeypatch, tmp_path, gh, failed=["Meta checks"], res=_meta_res(),
        snapshot=[{"name": "Meta checks", "bucket": "pass"}])
    assert llm.calls == []
    assert r.out[1].exit_code == 0
    assert not any("ci-fix skipped" in body for _pr, _title, body in gh.comments)


# ---------------------------------------------------------------------------
# Quoted proposals carry no live HTML comment marker (backlog#2078)
# ---------------------------------------------------------------------------

def test_quote_proposal_defangs_sticky_marker():
    """Defeats a jq `contains($m)` reader of the sticky marker."""
    held = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))))), "bin", "lib", "held-prs.sh")
    with open(held, encoding="utf-8") as fh:
        found = re.search(r"^HP_STICKY_MARKER='([^']+)'", fh.read(), re.M)
    assert found is not None
    marker = found.group(1)
    out = cifix_ship.quote_proposal("before\n" + marker + "\nafter", runner._redact)
    assert marker not in out
    assert "<!--" not in out


def test_quote_proposal_keeps_text_without_markers():
    assert (cifix_ship.quote_proposal("no markers here", lambda s: s)
            == "~~~\nno markers here\n~~~")
    for near_miss in ("<!- x", "<-- x", "a <! -- b", "-->"):
        assert (cifix_ship.quote_proposal(near_miss, lambda s: s)
                == "~~~\n" + near_miss + "\n~~~")
    once = cifix_ship._defang_markers("<!--<!---x")
    assert cifix_ship._defang_markers(once) == once


# ---------------------------------------------------------------------------
# Finished logs are trimmed for the prompt, with the full copy beside them
# ---------------------------------------------------------------------------

def test_ci_fix_loop_prompt_names_full_log(monkeypatch, tmp_path):
    prefix = "PHPUnit\tUNKNOWN STEP\t2026-12-07T00:00:00.0000000Z "
    body = "\n".join(
        [prefix + "##[group]Run actions/checkout@v4"]
        + [prefix + f"checkout line {i}" for i in range(50)]
        + [prefix + "##[group]Run vendor/bin/phpunit", prefix + "##[error]boom"]
    ) + "\n"
    calls: list[tuple] = []

    def fake_prompt(*a, **kw):
        calls.append((a, kw))
        return "p"

    monkeypatch.setattr(runner.cifix, "ci_fix_prompt", fake_prompt)
    gh = StateLogGh(state="FAILURE", bodies=[body])
    _r, llm, _waits = _state_run(monkeypatch, tmp_path, gh)
    assert len(llm.calls) == 1
    args, kwargs = calls[-1]
    full_path = os.path.join(str(tmp_path), "ci-fix-1", "PHPUnit.full.log")
    assert kwargs["full_log_paths"] == {"PHPUnit": full_path}
    with open(full_path, encoding="utf-8") as fh:
        assert fh.read() == body
    with open(args[3]["PHPUnit"], encoding="utf-8") as fh:
        assert fh.read().startswith("(" + cifix.FINISHED_LOG_LABEL)


def test_oversize_sentinel_quotes_placeholder():
    out = cifix_ship.quote_proposal(cifix_ship._OVERSIZE, str)
    assert out == cifix_ship.QUOTE_OVERSIZE
    assert "\0" not in out


def test_mask_public_raises_when_scan_unavailable():
    from harness import secret_scan

    def mask(text):
        raise secret_scan.ScanUnavailable("no scan")

    with pytest.raises(secret_scan.ScanUnavailable):
        cifix_ship.mask_public("some text", str, mask)
    assert cifix_ship.quote_proposal("some text", str, mask) == cifix_ship.QUOTE_WITHHELD

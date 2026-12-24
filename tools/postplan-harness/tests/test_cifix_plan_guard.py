"""ci-fix and the arm gate against the plan-file guard (backlog#2424)."""
from __future__ import annotations

import os
import sys
from types import SimpleNamespace

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import runner
from harness import cifix, cifix_ship, fidelity, plan_guard
from harness.ciwatch import CiOutcome

from test_arm_verdict_gate import _ArmGh, _passing_sticky_with_record
from test_armable import _c19, inputs
from test_cifix_ship import (_BLOCK_BODY, _BODY, _WAIVER, CiFixGit, MetaLogGh, ScriptedLlm,
                             _has, _run)

PLAN_BYTES = (b"# Plan\n\n```mutation\nrow: 1\n"
              b"check: python3 -m pytest -k test_old_name\n```\n")
RED = ["Plan checks"]
CIFIX_RESTORED = plan_guard.hold_reason("ci-fix", "restored")


def _plan(tmp_path):
    plan = tmp_path / "plan.md"
    plan.write_bytes(PLAN_BYTES)
    return plan


def _propose(body):
    def effect(kw):
        with open(os.path.join(kw["add_dirs"][0], cifix_ship.PROPOSAL_FILENAME), "w") as fh:
            fh.write(body)
    return effect


def _edit_plan(plan):
    def effect(kw):
        plan.write_bytes(PLAN_BYTES.replace(b"test_old_name", b"test_new_name"))
    return effect


def _renamed_row():
    return _BLOCK_BODY.replace("payload-one", "payload-two")


def _drive(monkeypatch, tmp_path, plan, *effects, body=_BLOCK_BODY, blockers=None):
    """Run the loop with `effects` as the ci-fix seat's side effects, CI staying red."""
    git, gh = CiFixGit(), MetaLogGh(body=body)
    llm = ScriptedLlm(list(effects))
    plan_guard.install(llm, str(plan), audit_dir=str(tmp_path / "audit"))
    if blockers:
        plan_guard.guard_arming(gh, blockers)
    r = _run(monkeypatch, tmp_path / "loop", git, gh, llm, failed=RED,
             commit=("b" * 40, "c" * 40, "d" * 40),
             rewatch=[CiOutcome(8, list(RED), "red")] * 3,
             live_watch=CiOutcome(8, list(RED), "red"))
    return r, llm


def _cifix_calls(llm):
    return [c for c in llm.calls if c[0] == "ci-fix"]


def test_refused_plan_checks_proposal_skips_attempt_two(monkeypatch, tmp_path):
    r, llm = _drive(monkeypatch, tmp_path, _plan(tmp_path), _propose(_renamed_row()))
    assert len(_cifix_calls(llm)) == 1
    assert _has(r.lines, "phase7 ci-fix: attempt 2 skipped - " + plan_guard.REFUSAL_HOLD)


def test_plan_restore_in_attempt_one_skips_attempt_two(monkeypatch, tmp_path):
    plan = _plan(tmp_path)
    r, llm = _drive(monkeypatch, tmp_path, plan, _edit_plan(plan))
    assert len(_cifix_calls(llm)) == 1
    assert plan.read_bytes() == PLAN_BYTES
    assert _has(r.lines, "phase7 ci-fix: attempt 2 skipped - " + CIFIX_RESTORED)
    assert "stale plan-checks row" in CIFIX_RESTORED


def test_other_refusal_reason_allows_attempt_two(monkeypatch, tmp_path):
    waiver = _BODY.replace("**no-adr:** tooling only", "<!-- no-adr: tooling only -->")
    r, llm = _drive(monkeypatch, tmp_path, _plan(tmp_path), _propose(waiver), body=_BODY)
    assert _has(r.lines, "body proposal refused (")
    assert len(_cifix_calls(llm)) >= 2
    assert not _has(r.lines, "attempt 2 skipped")


def test_waiver_refusal_with_a_changed_block_skips_attempt_two(monkeypatch, tmp_path):
    """The waiver is reported first; the hold must not depend on that order (backlog#2426)."""
    r, llm = _drive(monkeypatch, tmp_path, _plan(tmp_path),
                    _propose(_renamed_row() + _WAIVER))
    assert _has(r.lines, "body proposal refused (waiver change")
    assert len(_cifix_calls(llm)) == 1
    assert _has(r.lines, "phase7 ci-fix: attempt 2 skipped - " + plan_guard.REFUSAL_HOLD)


def test_standing_hold_skips_cifix(monkeypatch, tmp_path):
    r, llm = _drive(monkeypatch, tmp_path, _plan(tmp_path), blockers=lambda: ("x",))
    assert _cifix_calls(llm) == []
    assert _has(r.lines, "phase7 ci-fix: attempt 1 skipped - "
                         "a plan-guard hold already stands on this PR")


def test_rearm_inputs_carry_plan_guard_hold():
    assert runner.evaluate(inputs()).armed
    decision = runner.evaluate(runner._with_plan_guard_holds(inputs(), (CIFIX_RESTORED,)))
    assert not decision.armed
    assert "stale plan-checks row" in _c19(decision).reason


def _blocked_arm(tmp_path):
    gh = _ArmGh(armed=True, sticky=_passing_sticky_with_record(tmp_path))
    plan_guard.guard_arming(gh, lambda: (CIFIX_RESTORED,))
    lines: list[str] = []
    ok = runner._arm_open_pr(gh, 7, lines.append, verdict="READY", source="t")
    return ok, gh


def test_arm_blocked_by_plan_guard_never_arms(tmp_path):
    clean = _ArmGh()
    assert runner._arm_open_pr(clean, 7, lambda m: None, verdict="READY", source="t") is True
    assert clean.merges == [7]
    ok, gh = _blocked_arm(tmp_path)
    assert ok is False
    assert gh.merges == []
    assert gh.disarms == [7]


def test_held_marker_keeps_hold_without_blocker(tmp_path):
    _, gh = _blocked_arm(tmp_path)
    assert len(gh.stickies) == 1
    held = gh.stickies[0]
    assert fidelity.ARM_HELD_MARKER in held.splitlines()
    assert f"Auto-merge held: {CIFIX_RESTORED}" in held.splitlines()
    later = _ArmGh(sticky=held)
    log = lambda m: None
    ok = runner._arm_open_pr(later, 7, log, verdict=runner._sticky_gate_verdict(later, 7, log),
                             source="last sticky")
    assert ok is False and later.merges == []


def _diff(index="1111111..2222222", hunk="@@ -10,2 +10,3 @@", extra=""):
    return ("diff --git a/x.py b/x.py\n"
            f"index {index} 100644\n"
            "--- a/x.py\n+++ b/x.py\n"
            f"{hunk}\n context\n+added\n{extra} context\n")


class DiffGit:
    def __init__(self, diff=None):
        self.diff = diff or _diff()

    def diff_vs_base(self):
        return self.diff


def _sync(tmp_path, git, plan, llm):
    return runner._plan_guard_sync(
        llm, git, SimpleNamespace(path=str(plan)), lambda m: None,
        out_dir=str(tmp_path / "out"), live=False, state_dir=str(tmp_path / "state"),
        slug="my-slug")


def _fresh_llm(plan):
    llm = ScriptedLlm()
    plan_guard.install(llm, str(plan))
    return llm


def _record_refusal(tmp_path, git, plan):
    llm = _fresh_llm(plan)
    plan_guard.note_refusal(llm)
    assert _sync(tmp_path, git, plan, llm) == (plan_guard.REFUSAL_HOLD,)


def test_plan_edit_releases_record(tmp_path):
    plan, git = _plan(tmp_path), DiffGit()
    _record_refusal(tmp_path, git, plan)
    assert _sync(tmp_path, git, plan, _fresh_llm(plan)) == (plan_guard.REFUSAL_HOLD,)
    plan.write_bytes(PLAN_BYTES + b"\nfixed by a human\n")
    assert _sync(tmp_path, git, plan, _fresh_llm(plan)) == ()


def test_rebased_diff_keeps_record(tmp_path):
    plan = _plan(tmp_path)
    _record_refusal(tmp_path, DiffGit(), plan)
    rebased = DiffGit(_diff(index="3333333..4444444", hunk="@@ -40,2 +41,3 @@"))
    assert _sync(tmp_path, rebased, plan, _fresh_llm(plan)) == (plan_guard.REFUSAL_HOLD,)


def test_own_commit_keeps_standing_hold(tmp_path):
    plan, git = _plan(tmp_path), DiffGit()
    _record_refusal(tmp_path, git, plan)
    llm = _fresh_llm(plan)
    assert _sync(tmp_path, git, plan, llm) == (plan_guard.REFUSAL_HOLD,)
    git.diff = _diff(hunk="@@ -10,2 +10,4 @@", extra="+a later harness commit\n")
    assert _sync(tmp_path, git, plan, llm) == (plan_guard.REFUSAL_HOLD,)


def _sync_kw(tmp_path):
    return dict(out_dir=str(tmp_path / "out"), live=False, state_dir=str(tmp_path / "state"),
                slug="my-slug")


def test_rebase_with_changed_context_keeps_record(tmp_path):
    """The patch id moves when a neighbouring line changes; the hold must not."""
    plan = _plan(tmp_path)
    _record_refusal(tmp_path, DiffGit(), plan)
    rebased = _diff().replace("\n context\n", "\n context edited on master\n")
    assert fidelity.diff_patch_id(rebased) != fidelity.diff_patch_id(_diff())
    assert _sync(tmp_path, DiffGit(rebased), plan, _fresh_llm(plan)) == (plan_guard.REFUSAL_HOLD,)


def test_new_pr_change_releases_record(tmp_path):
    plan = _plan(tmp_path)
    _record_refusal(tmp_path, DiffGit(), plan)
    assert _sync(tmp_path, DiffGit(_diff(extra="+a human fix\n")), plan, _fresh_llm(plan)) == ()


def test_kill_after_the_opening_sync_keeps_a_carried_hold(tmp_path):
    """The run commits, then dies before any other sync: the moved key must not release."""
    plan, git, kw = _plan(tmp_path), DiffGit(), _sync_kw(tmp_path)
    _record_refusal(tmp_path, git, plan)
    obj, log = SimpleNamespace(path=str(plan)), lambda m: None
    runner._plan_guard_sync(_fresh_llm(plan), git, obj, log, opening=True, **kw)
    git.diff = _diff(extra="+a harness commit\n")
    got = _sync(tmp_path, git, plan, _fresh_llm(plan))
    assert got[0] == plan_guard.REFUSAL_HOLD and "must delete" in got[1]


def test_orderly_exit_gives_a_carried_hold_its_key_back(tmp_path):
    plan, git, kw = _plan(tmp_path), DiffGit(), _sync_kw(tmp_path)
    _record_refusal(tmp_path, git, plan)
    obj, log, llm = SimpleNamespace(path=str(plan)), lambda m: None, _fresh_llm(plan)
    runner._plan_guard_sync(llm, git, obj, log, opening=True, **kw)
    res = SimpleNamespace(terminal=runner.TerminalState.FAILED, pr_number=7)
    gh = _ArmGh(armed=True)
    runner._plan_guard_hold_on_exit(llm, git, gh, res, obj, log, **kw)
    assert gh.disarms == []
    plan.write_bytes(PLAN_BYTES + b"\nfixed by a human\n")
    assert _sync(tmp_path, git, plan, _fresh_llm(plan)) == ()


def test_unreadable_diff_still_records_this_runs_hold(tmp_path):
    plan = _plan(tmp_path)
    _record_refusal(tmp_path, DiffGit("no diff here"), plan)
    assert _sync(tmp_path, DiffGit(), plan, _fresh_llm(plan))[0] == plan_guard.REFUSAL_HOLD


def _exit_with_hold(tmp_path, terminal):
    plan, git = _plan(tmp_path), DiffGit()
    llm = _fresh_llm(plan)
    plan_guard.note_refusal(llm)
    gh = _ArmGh(armed=True, sticky=_passing_sticky_with_record(tmp_path))
    kw = dict(out_dir=str(tmp_path / "out"), live=False,
              state_dir=str(tmp_path / "state"), slug="my-slug")
    plan_obj = SimpleNamespace(path=str(plan))
    plan_guard.guard_arming(
        gh, lambda: runner._plan_guard_sync(llm, git, plan_obj, lambda m: None, **kw))
    res = SimpleNamespace(terminal=terminal, pr_number=7)
    runner._plan_guard_hold_on_exit(llm, git, gh, res, plan_obj, lambda m: None, **kw)
    return plan, git, gh


def test_failed_exit_records_disarms_and_marks_the_hold(tmp_path):
    plan, git, gh = _exit_with_hold(tmp_path, runner.TerminalState.FAILED)
    assert gh.disarms == [7]
    assert fidelity.ARM_HELD_MARKER in gh.stickies[-1].splitlines()
    assert _sync(tmp_path, git, plan, _fresh_llm(plan)) == (plan_guard.REFUSAL_HOLD,)


def test_non_failed_exit_records_without_marking(tmp_path):
    plan, git, gh = _exit_with_hold(tmp_path, runner.TerminalState.ALREADY_SHIPPED)
    assert gh.disarms == [] and gh.stickies == []
    assert _sync(tmp_path, git, plan, _fresh_llm(plan)) == (plan_guard.REFUSAL_HOLD,)


def test_cifix_prompt_says_plan_files_read_only():
    prompt = cifix.ci_fix_prompt(4242, 1, ["PHPUnit"], {}, "/tmp/d.patch", [])
    assert "read-only for you" in prompt
    assert "stale" in prompt


def test_replay_example_run_log_shape(monkeypatch, tmp_path):
    plan = _plan(tmp_path)
    edit, propose = _edit_plan(plan), _propose(_renamed_row())

    def both(kw):
        edit(kw)
        propose(kw)

    order: list[str] = []
    git, gh, llm = CiFixGit(), MetaLogGh(body=_BLOCK_BODY), ScriptedLlm([both])
    # The guard and the loop write one audit log in a real run, so share one here.
    plan_guard.install(llm, str(plan), audit_dir=str(tmp_path / "audit"), log=order.append)
    real_loop = runner._ci_fix_loop

    def loop(git_, gh_, llm_, log, res, **kw):
        def tee(line):
            order.append(line)
            log(line)
        return real_loop(git_, gh_, llm_, tee, res, **kw)

    monkeypatch.setattr(runner, "_ci_fix_loop", loop)
    _run(monkeypatch, tmp_path / "loop", git, gh, llm, failed=RED,
         commit=("b" * 40, "c" * 40), rewatch=[CiOutcome(8, list(RED), "red")] * 2,
         live_watch=CiOutcome(8, list(RED), "red"))

    def at(needle):
        return next(i for i, line in enumerate(order) if needle in line)

    # The guard restores as the seat returns, so its line lands before the loop reads
    # the proposal.
    assert (at("plan-guard: ci-fix -> restored")
            < at("phase7 ci-fix: body proposal refused (plan-checks block change)")
            < at("phase7 ci-fix: attempt 2 skipped - "))
    assert not _has(order, "ci-fix attempt 2:")
    assert len(_cifix_calls(llm)) == 1
    assert plan.read_bytes() == PLAN_BYTES
    reasons = plan_guard.hold_reasons(llm)
    assert plan_guard.REFUSAL_HOLD in reasons
    assert CIFIX_RESTORED in reasons


class StickyGh(MetaLogGh):
    """An armed PR with a passing sticky, as the main path leaves it before ci-fix."""

    def __init__(self, sticky):
        super().__init__(body=_BLOCK_BODY)
        self.sticky, self.stickies = sticky, []

    def pr_auto_merge_armed(self, pr):
        return not self.disarmed

    def pr_arm_sticky_body(self, pr):
        return self.stickies[-1] if self.stickies else self.sticky

    def pr_sticky_verdict(self, pr, body):
        self.stickies.append(body)
        return "1"


def _drive_sticky(monkeypatch, tmp_path, commit):
    plan = _plan(tmp_path)
    gh = StickyGh(_passing_sticky_with_record(tmp_path))
    llm = ScriptedLlm([_edit_plan(plan)])
    plan_guard.install(llm, str(plan))
    plan_guard.guard_arming(gh, lambda: plan_guard.hold_reasons(llm))
    git = CiFixGit()
    _run(monkeypatch, tmp_path / "loop", git, gh, llm, failed=RED, commit=commit,
         rewatch=[CiOutcome(8, list(RED), "red")], live_watch=CiOutcome(8, list(RED), "red"))
    return git, gh


def test_sticky_is_held_after_a_fix_push(monkeypatch, tmp_path):
    git, gh = _drive_sticky(monkeypatch, tmp_path, commit=("b" * 40,))
    assert git.pushes == 1
    assert fidelity.sticky_arming_verdict(gh.stickies[-1]) is None
    assert gh.disarmed == [4242]
    assert f"Auto-merge held: {CIFIX_RESTORED}" in gh.stickies[-1].splitlines()


def test_sticky_is_held_when_the_attempt_pushes_nothing(monkeypatch, tmp_path):
    git, gh = _drive_sticky(monkeypatch, tmp_path, commit=("",))
    assert git.pushes == 0
    assert gh.disarmed == [4242]
    assert fidelity.ARM_HELD_MARKER in gh.stickies[-1].splitlines()


# --- backlog#2441: NOT-APPLIED plan rows in the ci-fix loop -----------------------

from harness.adapters.gitad import PLAN_ROWS_KIND
from harness.state import HarnessError, RunResult, TerminalState
from test_cifix_ship import CiFixGit as _CiFixGit

NA_REPORT = "NOT-APPLIED row 7 — match occurs 0 times in mod.py (need exactly 1)"


def _drive_rows(monkeypatch, tmp_path, *, git, commit, res=None):
    gh, llm = MetaLogGh(body=_BLOCK_BODY), ScriptedLlm()
    r = _run(monkeypatch, tmp_path / "loop", git, gh, llm, failed=RED, commit=commit,
             res=res, rewatch=[CiOutcome(8, list(RED), "red")] * 3,
             live_watch=CiOutcome(8, list(RED), "red"))
    return r, llm


def test_cifix_push_refused_for_plan_rows_continues_loop(monkeypatch, tmp_path):
    git = _CiFixGit(push_errors=[HarnessError(PLAN_ROWS_KIND, "git push: PLAN-ROWS-NOT-APPLIED:")])
    r, llm = _drive_rows(monkeypatch, tmp_path, git=git, commit=("b" * 40, "c" * 40))
    assert _has(r.lines, "ci-fix attempt 1: model=")
    assert _has(r.lines, "outcome=plan-rows")
    assert _has(r.lines, "push refused, plan rows NOT-APPLIED; next iteration re-anchors")
    assert not _has(r.lines, "outcome=error:plan-rows")
    assert len(_cifix_calls(llm)) >= 2


def test_reanchor_with_no_code_diff_rewrites_plan_checks_block(monkeypatch, tmp_path):
    takes = [["7"]]
    monkeypatch.setattr(plan_guard, "take_reanchored", lambda llm: takes.pop(0) if takes else [])
    steps: list[tuple] = []
    monkeypatch.setattr(runner, "_plan_checks_step",
                        lambda *a, **kw: steps.append(a) or ())
    git = _CiFixGit()
    r, _llm = _drive_rows(monkeypatch, tmp_path, git=git, commit=("",))
    assert len(steps) == 1
    assert git.pushes == 0          # nothing local to push: HEAD is the watched sha
    assert _has(r.lines, "ci-fix attempt 1: model=")
    assert [ln for ln in r.lines if "ci-fix attempt 1: model=" in ln][0].endswith(
        "outcome=re-anchored sha=" + "a" * 8)
    assert not [ln for ln in r.lines if "ci-fix attempt 1: model=" in ln and "no-change" in ln]


def test_reanchor_prompt_lists_not_applied_rows(monkeypatch, tmp_path):
    plan = _plan(tmp_path)
    res = RunResult(terminal=TerminalState.FAILED)
    res.plan = SimpleNamespace(found=True, path=str(plan))
    seen: list = []

    def fake_rows(plan_path, worktree):
        seen.append(plan_path)
        return frozenset({"7"}), NA_REPORT
    monkeypatch.setattr(runner.plan_reanchor, "not_applied_rows", fake_rows)
    _r, llm = _drive_rows(monkeypatch, tmp_path, git=_CiFixGit(), commit=("b" * 40,), res=res)
    prompt = _cifix_calls(llm)[0][1]
    assert cifix.REANCHOR_TEXT in prompt
    assert NA_REPORT in prompt
    assert seen and seen[0] == str(plan)
    assert "One exception: when a REANCHOR section follows" in prompt

#!/usr/bin/env python3
"""Compiled post-plan runner — the phase sequencer.

Code owns: sequencing, classification, conformance, verification aggregation,
all fifteen arming conditions, numbered 1–15 as in the skill ((11) unresolved review-thread
findings via bin/lib/pr-armable.sh, (12) retired with the Phase 5.5 review, (13) the
plan-slug-drift hold, (14) the conflict-resolved flag, (15) already-red CI checks), the Phase 5.5 sticky verdict comment, the review-owed decision that follows it,
CI-watch interpretation, terminal states,
side-effect gating, and the audit log. Bounded LLM calls own: PR copy, review/security
judgment, finding scoring, and plan-blind manual-step classification.

Modes:
  replay           — point-in-time fixture from a historical trace; gh mutations
                     are recorded intents (out/actions.jsonl), never executed.
  isolated         — live git worktree + live verify, gh mutations record-only.
  isolated --live  — the INSTALLED mode (approved 2026-07-16): push to origin,
                     execute the eight allowlisted gh mutations (still audited to
                     actions.jsonl), watch CI. Phase 9 records a memory-save
                     intent only (no memory or registry write); Phase 10 is a
                     logged skip; Phase 11 removes the LLM adapter's temp cwd.
"""
from __future__ import annotations

import argparse
import contextlib
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
HARNESS_ROOT = os.path.dirname(os.path.abspath(__file__))

from harness import (adr_draft, body_numbers, cifix, cifix_ship, ciwatch, conformance, conformance_fix, fidelity, gatefix, gitutil, history_shape, holdrepeat, how_to_revert, llm_calls,
                     manual_rows, manual_testing, metafix, outcome_log, outofscope, plan_guard, prosefix, public_cut, rebase_cause, rules_budget_carveout,
                     same_run_threads, schemas, scope_conformance, secret_scan, statefile, usage_pause)
from harness import labels
from harness.labels import NON_HOLDING_LABELS
from harness import conflict_report
from harness import manual_html
from harness import armable as _armable_mod
from harness import trace_pinned
from harness import parity_lane
from harness import plan_reanchor
from harness.armable import (AGGREGATOR_CONTEXT, ArmInputs, conflict_flag_path, conflict_verdict_for, evaluate,
                             manual_testing_clearance, manual_testing_state, meta_checks_clearance,
                             meta_checks_flag_path)

# Directory of the pre-push meta-checks flag. Module-level so tests monkeypatch it
# (`monkeypatch.setattr(runner, "META_CHECKS_TMP_DIR", str(tmp_path))`) and never
# read or delete the real /tmp flag. Not an env var on purpose: nothing outside the
# test suite should be able to redirect where condition (16) looks.
META_CHECKS_TMP_DIR = "/tmp"
from harness.classify import (BACKLOG_REPO,
                              strip_runner_blocks,
                              MANUAL_TESTING_SENTINEL, MANUAL_TESTING_SENTINEL_STATIC,
                              render_after_merge_block, upsert_after_merge,
                              backlog_closes_mismatch, classify, files_from_diff,
                              modified_files_from_diff,
                              name_status_text, normalize_backlog_closes, numstat_text,
                              qualify_backlog_refs,
                              render_gate_fix, render_merge_digest,
                              render_residual_phases,
                              extract_scope_reasons, first_unhidden,
                              indent_example_manual_headings,
                              numstat_counts,
                              render_scope_notes,
                              strip_change_blocks, upsert_manual_confirmation,
                              upsert_reviewer_verification,
                              strip_manual_testing_section, strip_truncation_hedge,
                              upsert_plan_checks, extract_plan_checks, upsert_gate_fix,
                              remove_merge_digest, upsert_merge_digest,
                              upsert_outcome_line, upsert_residual_phases,
                              upsert_scope_notes,
                              render_close_calls, upsert_close_calls)
from harness.gate_backtest import upsert_gate_backtest
from harness import merge_danger
from harness import savedline
from harness.merge_danger import parse_merge_danger, render_merge_danger
from harness import owner_intent
from harness.plain_brackets import plain_brackets, plain_summary
from harness import review_done
from harness import slim_reuse, slim_review
from harness import sticky_mask
from harness import jsb_proof
from harness.gate_backtest_replay import gate_backtest_result
from harness.planfile import golden_reason_usable, locate_plan, plan_candidates
from harness.adaptations import audit_lines_for_adaptations
from harness import snapshot_regen
from harness import visible_text
from harness import baseline_guard
from harness.state import (OUTPUT_KEEP, PRECOMMIT_HANG, SUBPROCESS_TIMEOUT, HarnessError, RunResult, TerminalState,
                           UsageLedger)
from harness.thread_ingestion import fetch_trusted_threads, run_thread_ingestion
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.adapters.gitad import (LiveGit, MASTER_REVIEW_BASE, PLAN_ROWS_KIND, RULE_OVER_MARKER, SKILL_OVER_MARKER,
                                    ReplayGit, classify_local_gate_denial,
                                    cut_output, is_stale_base, is_stale_lease,
                                    DEAD_GLOB_MARKER, STUB_POINTER_MARKER,
                                    UNCOVERED_FILE_MARKER,
                                    UNLISTED_RULE_MARKER, MISSING_RULE_MARKER)
from harness.adapters.llm import ClaudeCli, FixtureLlm, TOOLED_TIMEOUT, reap_live_groups
from harness.adapters.probe import FixtureProbe, LiveProbe
from harness.adapters.verify import LiveVerify, ReplayVerify, aggregate, fail_log_lines, timing_log_line, tracks_log_line

# ── SIGTERM handler — abort any in-progress rebase before the process dies ───
_active_git: "LiveGit | None" = None  # set once in run() for the isolated/live path
_active_audit: "list[str] | None" = None  # the live run's audit list; read by the SIGTERM handler
# Set while the red-CI rescue's ci-fix runs: os._exit skips its `finally`.
_active_rescue_cleanup: "Callable[[], None] | None" = None
_active_llm: object | None = None  # the run's adapter; the SIGTERM handler settles its plan guard
_RESCUE_CLEANUP_WAIT_SECS = 90


def _last_audit_phase(audit) -> str:
    """The most recent `phaseN[.x]` token in the audit trail, or "start"."""
    for line in reversed(list(audit or [])[-200:]):
        m = re.search(r"\bphase\d+(?:\.\d+)?[a-z]?\b", line)
        if m:
            return m.group(0)
    return "start"


# The run log path, moved out of os.environ by main() so no child process inherits it.
_claimed_log_path: str | None = None


def _claim_log_path() -> None:
    """Move POSTPLAN_LOG_PATH from os.environ into this module. Every child the runner
    starts copies os.environ, and a child that installed the SIGTERM handler used to
    append a false KILLED line to the live run log (backlog 1591)."""
    global _claimed_log_path
    _claimed_log_path = os.environ.pop("POSTPLAN_LOG_PATH", None)


def _run_log_path() -> str:
    """The run log path: the env value when set, else the one main() claimed. The env
    comes first so a driver that installs the handler without main() still works."""
    return os.environ.get("POSTPLAN_LOG_PATH") or _claimed_log_path or ""


def _write_killed_line(signum: int) -> None:
    """Append one `RESULT: post-plan KILLED` line to the run log (_run_log_path). stdout is only
    flushed at exit, so without this a killed run leaves an empty log. One os.write on an
    O_APPEND fd (no buffered file object); never raises."""
    path = _run_log_path()
    if not path:
        return
    try:
        line = (f"RESULT: post-plan KILLED (signal {signum}) at "
                f"{_last_audit_phase(_active_audit)}\n")
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o644)
        try:
            os.write(fd, line.encode())
        finally:
            os.close(fd)
    except Exception:
        pass


def _run_rescue_cleanup() -> None:
    """Run the pending red-CI rescue cleanup, if any, from the SIGTERM handler. It runs
    on a side thread with a bounded join: the interrupted main thread may hold a lock
    the cleanup needs, and a hung gh call must not keep a killed run alive. Never raises."""
    cleanup = _active_rescue_cleanup
    if cleanup is None:
        return
    try:
        import threading
        worker = threading.Thread(target=cleanup, daemon=True)
        worker.start()
        worker.join(_RESCUE_CLEANUP_WAIT_SECS)
    except Exception:
        pass


def _install_sigterm_handler() -> None:
    """Install a SIGTERM handler that cleans up any in-progress rebase."""
    import signal

    def _sigterm_handler(signum: int, frame: object) -> None:  # type: ignore[type-arg]
        # Kill bounded children (git, hooks, claude -p) first: they run in their own
        # sessions, and emergency_abort's git calls would race a live child's index.lock.
        killed = []
        try:
            killed = reap_live_groups()
        except Exception:
            pass
        # The seat is dead, so nothing else edits the plan. Restore it and record the hold
        # before the git cleanup, which can take longer than the caller waits to SIGKILL us.
        try:
            plan_guard.settle(_active_llm)
        except Exception:
            pass
        git = _active_git
        if git is not None:
            try:
                git.killed_children = killed or []
                git.emergency_abort()
            except Exception:
                pass
        _write_killed_line(signum)
        _run_rescue_cleanup()
        os._exit(128 + signum)

    signal.signal(signal.SIGTERM, _sigterm_handler)


def _post_status_label(gh, pr):
    if not pr:
        return
    # Set only by bin/post-plan-now; runs outside it never mark the PR, so nothing
    # is left orphaned when no wrapper exists to remove the label.
    label = os.environ.get("POSTPLAN_STATUS_LABEL")
    if not label:
        return
    try:
        gh.pr_status_label(pr, label)
    except Exception:
        pass


def _recheck_manual_rows(llm, probe, plan, cls, log, res) -> list:
    """Phase 6 attempt-then-demote: may drop a truly-manual row only when a
    concrete probe ran and returned (True, _). Any exception keeps all rows.
    Logs one line per row and appends each demotion to res.manual_demotions."""
    try:
        items = llm.call(
            "manual-recheck", "sonnet",
            llm_calls.manual_recheck_prompt(plan.truly_manual_rows, cls),
            schemas.validate_manual_recheck,
        )
    except Exception as exc:  # noqa: BLE001
        log(f"phase6 recheck: LLM call failed ({exc}) — keeping all rows held")
        return list(plan.truly_manual_rows)

    by_n = {item["n"]: item for item in items}
    surviving = []
    for row in plan.truly_manual_rows:
        n = int(row.number)
        item = by_n.get(n)
        if item is None or item.get("hold"):
            log(f"phase6 recheck: row {n} held (hold=true or absent)")
            surviving.append(row)
            continue
        argv = item.get("probe")
        if not isinstance(argv, list) or not argv:
            log(f"phase6 recheck: row {n} held (invalid probe)")
            surviving.append(row)
            continue
        ok, detail = probe.run(argv)
        if ok:
            log(f"phase6 recheck: row {n} demoted via {argv}")
            res.manual_demotions.append({"row": n, "argv": argv, "exit_ok": True})
        else:
            log(f"phase6 recheck: row {n} held via {argv} ({cut_output(detail, 80)})")
            surviving.append(row)
    return surviving


_rebase_cause_runners = rebase_cause.live_runners   # tests monkeypatch this to inject a fake gh


def _classify_rebase_block(git, head_sha, plain, onto, reason) -> str:
    """Render the cause of a declined rebase. Never raises; never changes the exit code."""
    try:
        worktree = getattr(git, "worktree", "") or os.getcwd()
        run_git, run_gh = _rebase_cause_runners(worktree)
        cause = rebase_cause.classify_rebase_block(
            tuple(plain) or tuple(onto), reason, head_sha=head_sha,
            branch=git.branch(), run_git=run_git, run_gh=run_gh)
    except Exception as exc:  # the classifier is advisory; the block must still raise
        cause = rebase_cause.RebaseBlockCause(
            rebase_cause.CAUSE_UNKNOWN, tuple(plain) or tuple(onto),
            note=f"classifier error: {type(exc).__name__}")
    return cause.render()


def _record_failure_context(res: RunResult, e: HarnessError) -> None:
    """Copy the failing command and its output tail from a HarnessError onto the result.
    Both fields are redacted before storage. res.error stays raw in memory for the
    classifiers; _finish redacts it when writing result.json."""
    res.error_cmd = public_cut.stored(e.cmd) or None
    # Mask the whole output, then keep its tail: a cut can leave half a secret behind.
    res.error_output_tail = public_cut.stored(e.full_output, OUTPUT_KEEP) or None



# A "Plan checks" check in one of these states fails condition (19). Pending, queued,
# running, success and a missing entry add nothing: the required context and the
# All checks settled job keep GitHub from merging until the job passes.
_PLAN_CHECKS_FAILED_STATES = frozenset({"FAILURE", "CANCELLED", "TIMED_OUT", "ERROR",
                                        "STARTUP_FAILURE", "ACTION_REQUIRED"})


def _plan_checks_step(gh, plan, worktree, pr, live, log, fixture=None,
                      encoder="bin/lib/plan-checks-block") -> tuple[str, ...] | None:
    """Plan checks (ADR-0244): write the plan-checks block and label, read the CI result.

    Returns condition (19)'s hold reasons; () means nothing holds and None means the step
    did not run. Replay reads `plan_checks_holding` from the fixture. A run with no plan
    has nothing for CI to run. A live run with no PR returns None, so (19) holds. Each
    live fault adds a reason and the step goes on, so the hold text lists every fault.
    A raised error fails closed with one reason.
    """
    if not live:
        return tuple((fixture or {}).get("plan_checks_holding") or ())
    if plan is None or not getattr(plan, "found", False) or not getattr(plan, "path", None):
        log("plan-checks: no plan — nothing to write")
        return ()
    if not pr:
        log("plan-checks: no PR — condition (19) holds")
        return None
    reasons: list[str] = []
    try:
        proc = subprocess.run([encoder, "encode", plan.path], cwd=worktree,
                              capture_output=True, text=True, timeout=120)
        if proc.returncode != 0:
            reasons.append(f"plan-checks block could not be built (exit {proc.returncode})")
        else:
            block = proc.stdout
            cur = gh.pr_body_fresh() or ""
            if not cur:
                reasons.append("PR body read empty, so the plan-checks block was not written")
            else:
                new = upsert_plan_checks(cur, block)
                if new != cur:
                    gh.pr_edit_body(pr, new)
            if extract_plan_checks(gh.pr_body_fresh() or "") != block.strip():
                reasons.append("plan-checks block missing or stale in the PR body")
            # After the block, so a CI run that sees the label finds the block beside it.
            if not gh.pr_label_add_checked(pr, "plan-checks"):
                reasons.append("could not add the plan-checks label")
            for c in gh.pr_checks_json(pr) or []:
                state = str(c.get("state") or "").upper()
                if c.get("name") == "Plan checks" and state in _PLAN_CHECKS_FAILED_STATES:
                    reasons.append(f"Plan checks CI job concluded {state}")
    except (HarnessError, OSError, subprocess.SubprocessError) as e:
        log(f"plan-checks: step failed ({e.__class__.__name__}: {e})")
        return (f"plan-checks step failed ({e.__class__.__name__})",)
    for r in reasons:
        log(f"plan-checks HOLD: {r}")
    return tuple(reasons)


def run(fixture: dict | None, out_dir: str, llm, *, mode: str = "replay",
        worktree: str | None = None, headless: bool = True,
        plans_dir: str | None = None, live: bool = False,
        explicit_path: str | None = None,
        probe=None, state_dir: str | None = None, rebase_only: bool = False,
        red_ci_rescue: bool = False, thread_rescue: bool = False) -> RunResult:
    """One pass, plus at most one re-run when a merged stacked child PR moved the
    branch after the review pass. The re-run repeats review, CI and every arming condition
    on the adopted tree; a second move there fails closed as remote-head-diverged."""
    kw = dict(mode=mode, worktree=worktree, headless=headless, plans_dir=plans_dir,
              live=live, explicit_path=explicit_path, probe=probe,
              state_dir=state_dir, rebase_only=rebase_only, red_ci_rescue=red_ci_rescue,
              thread_rescue=thread_rescue)
    res = _run_pass(fixture, out_dir, llm, stacked_restarts=0, defer_llm_close=True, **kw)
    if res.error_kind != "stacked-child-restart":  # no stacked child adopted
        return res
    adopted = res.stacked_child_restart
    res2 = _run_pass(fixture, out_dir, llm, stacked_restarts=1,
                     prior_audit=_read_audit(out_dir), **kw)
    if res2.error_kind == "stacked-child-restart":
        res2.error_kind = "remote-head-diverged"  # second move after the one restart
        res2.error = "remote-head-diverged: remote moved again after one stacked-child restart"
    res2.stacked_child_restart = adopted
    return res2


def _should_close_llm(defer_llm_close: bool, res: RunResult) -> bool:
    """False only for a first pass that ends in a stacked-child restart."""
    return not (defer_llm_close and res.error_kind == "stacked-child-restart")


def _read_audit(out_dir: str) -> list[str]:
    try:
        with open(os.path.join(out_dir, "audit.log")) as fh:
            return fh.read().splitlines()
    except OSError:
        return []


def _run_pass(fixture: dict | None, out_dir: str, llm, *, mode: str = "replay",
              worktree: str | None = None, headless: bool = True,
              plans_dir: str | None = None, live: bool = False,
              explicit_path: str | None = None,
              probe=None, state_dir: str | None = None, rebase_only: bool = False,
              red_ci_rescue: bool = False,
              thread_rescue: bool = False,
              stacked_restarts: int = 0,
              prior_audit: list[str] | None = None,
              defer_llm_close: bool = False) -> RunResult:
    os.makedirs(out_dir, exist_ok=True)
    run_started = time.time()
    ledger = llm.ledger
    audit: list[str] = list(prior_audit or [])

    # audit.log is the ONLY mid-run progress signal bin/fleet-status can read for a
    # harness run. The other two sources it tries both come up empty here: the harness
    # prints nothing until exit (so the /tmp log tails to nothing), and its bounded
    # `claude -p` calls carry no --session-id, so the transcript glob keyed on the
    # producer's sidecar uuid never resolves. Without this mirror every harness row
    # shows the "no output yet" placeholder for the whole run.
    #
    # _finish still rewrites the file whole at exit. This is a live mirror of the same
    # lines in the same format, not a second one -- the final bytes are unchanged, which
    # is what keeps the existing audit.log assertions valid. Truncated here so a reused
    # out_dir can never serve the previous run's tail as this run's progress.
    audit_path: str | None = os.path.join(out_dir, "audit.log")
    try:
        with open(audit_path, "w") as fh:
            fh.write("".join(line + "\n" for line in audit))
    except OSError:
        audit_path = None

    def log(msg: str) -> None:
        line = f"[{time.strftime('%H:%M:%S')}] {msg}"
        audit.append(line)
        if audit_path is None:
            return
        # A progress mirror must never be able to fail a run.
        try:
            with open(audit_path, "a") as fh:
                fh.write(line + "\n")
        except OSError:
            pass

    guard_dir = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
    candidates, recovered = None, ()
    if mode == "replay":
        assert fixture is not None
        git, gh = ReplayGit(fixture), RecordingGh(out_dir, fixture)
        verifier = ReplayVerify(fixture)
        if probe is None:
            probe = FixtureProbe(fixture)
        slug = fixture.get("slug", "unknown")
        plan = locate_plan(slug, content_override=fixture.get("plan_content") or None)
    else:
        assert worktree
        git = LiveGit(worktree, push_remote="origin" if live else None, llm=llm,
                      state_dir=_state_dir(out_dir, live, state_dir))
        global _active_git
        _active_git = git
        slug = git.branch()
        # Once per run, before the first rebase: clear a stale auto-resolved list from a
        # previous run of this branch. Per-rebase purges must not touch it (BEHIND retries).
        from harness.conflict import purge_autoresolved_list
        purge_autoresolved_list(slug.replace("/", "-"))
        gh = LiveGh(out_dir, worktree, slug) if live else RecordingGh(out_dir)
        gh = usage_pause.dedupe_on_resume(gh, worktree, out_dir)   # ADR-0143 addendum: no double post on resume
        verifier = LiveVerify(worktree)
        if probe is None:
            probe = LiveProbe(repo_root=worktree)
        candidates = lambda: plan_candidates(slug, plans_dir)
        # A killed run may have left an agent's plan edit in place: undo it before the plan
        # is chosen, or this run would trust it.
        recovered = plan_guard.recover(llm, guard_dir, slug, candidates, log)
        plan = locate_plan(slug, plans_dir=plans_dir, explicit_path=explicit_path)

    plan_guard.install(llm, getattr(plan, "path", None),
                       audit_dir=os.path.join(out_dir, "plan-guard") if out_dir else None,
                       log=log, worktree=worktree, slug=slug, state_dir=guard_dir,
                       candidates=candidates, recovered=recovered)
    global _active_llm
    _active_llm = llm
    guard_kw = dict(out_dir=out_dir, live=live, state_dir=state_dir, slug=slug)
    plan_guard.guard_arming(gh, lambda: _plan_guard_sync(llm, git, plan, log, **guard_kw))
    # Read a prior hold before any commit.
    _plan_guard_sync(llm, git, plan, log, opening=True, **guard_kw)

    res = RunResult(terminal=TerminalState.FAILED, slug=slug, plan=plan,
                    ledger=ledger, audit=audit)
    global _active_audit
    _active_audit = audit
    res.fired_by = _fired_by()
    log(f"postplan: fired-by={res.fired_by}")
    state = statefile.StateFile(os.path.join(_state_dir(out_dir, live, state_dir), statefile.safe_slug(slug) + ".json"), slug, git, out_dir, log)
    log(f"phase1 plan: found={plan.found} "
        f"golden_change={getattr(plan, 'golden_change', '')!r} "
        f"matrix={plan.has_matrix} critical_files={len(plan.critical_files)} "
        f"slug_drift={plan.slug_drift or '-'} plan_source={plan.plan_source or '-'}")

    bg_ci = None       # background CI watch handle; reaped in the finally below

    try:
        # ---- Phase 2/3: ship + classify -------------------------------
        if mode != "replay":
            _reconcile_paused_edit(state, res, worktree, log)
            git.stage_all()
            if live:
                git.fetch_base()
        diff = git.diff_vs_base()
        if not diff.strip():
            res.terminal = TerminalState.NOTHING_TO_SHIP
            log("phase2: empty diff vs base — nothing to ship")
            return _finish(res, out_dir)
        files = git.changed_files()
        # Rename sources included; read ONLY by the conformance check. classify(),
        # scope conformance and denied_gate_edits keep `files`, or an old path
        # would surface as UNPLANNED-FILE and create a new hold.
        conf_files = git.conformance_files()
        cls = classify(files, diff, git.modified_files())
        res.classification = cls
        log("phase3 classify:\n" + cls.summary())

        # Conflict probe: predict a rebase conflict before the LLM body check spends a call.
        # A git error here means "no prediction", so the run falls through and the real
        # rebase_onto() below stays authoritative. A predicted conflict propagates to the
        # outer `except HarnessError`, which sets error_kind="rebase-conflict" (exit 3 via
        # _FAIL_CLOSED_KINDS). This is the same terminal the post-commit rebase arm reaches.
        # With an LLM wired, the probe also exits 3 when resolver_refusal_reason() names a
        # conflict the resolver is certain to refuse; any other predicted conflict is advisory.
        if live:
            try:
                conflict_files = git.predict_rebase_conflict()
            except HarnessError as e:
                conflict_files = ()
                log(f"phase2: conflict probe git error -- {e.detail}; falling through")
            if conflict_files:
                log(f"phase2: merge-tree probe predicted a rebase conflict on {git.branch()}")
                log("phase2: conflicted paths (probe) = "
                    f"{', '.join(conflict_files) or '-'}")
                if getattr(git, 'llm', None) is None:
                    log("phase2: no LLM resolver -- stopping before body check (exit 3)")
                    raise HarnessError(
                        "rebase-conflict",
                        f"predicted by merge-tree probe vs origin/master: "
                        f"{', '.join(conflict_files)}")
                refusal_fn = getattr(git, 'resolver_refusal_reason', None)
                refusal = refusal_fn() if callable(refusal_fn) else None
                if refusal is not None:
                    log(f"phase2: LLM resolver would refuse ({refusal}) -- "
                        "stopping before body check (exit 3)")
                    raise HarnessError(
                        "rebase-conflict",
                        f"predicted by merge-tree probe vs origin/master: "
                        f"{', '.join(conflict_files)}; resolver would refuse: {refusal}")
                log("phase2: LLM resolver active -- probe is advisory, falling through to rebase_onto()")

        if rebase_only:
            ok, why, ro_pr, ro_hold = _rebase_only_gate(
                git, gh, slug, worktree, out_dir, live, state_dir, mode, log, plan=plan)
            if ok:
                return _rebase_only(res, git, gh, ro_pr, ro_hold, worktree, diff, log, out_dir,
                                    slug=slug, live=live, state_dir=state_dir, plan=plan,
                                    llm=llm)

        if red_ci_rescue:
            ok, why, rc_pr, rc_hold, _rc_fp = _red_ci_rescue_gate(
                git, gh, slug, worktree, out_dir, live, state_dir, mode, log, plan)
            if ok:
                return _red_ci_rescue(res, git, gh, llm, rc_pr, rc_hold, worktree, diff,
                                      log, out_dir, slug=slug, live=live,
                                      state_dir=state_dir, plan=plan, mode=mode,
                                      fixture=fixture, run_started=run_started)

        if thread_rescue:
            ok, why, tr_pr = _thread_rescue_gate(
                git, gh, slug, worktree, out_dir, live, state_dir, mode, log)
            if not ok:
                # Never fall through: the full path would re-review and re-arm an armed PR.
                res.thread_rescue = {"outcome": f"not-eligible: {why}"}
                res.terminal = TerminalState.REBASED_HELD
                return _finish(res, out_dir)
            return _thread_rescue(res, git, gh, llm, tr_pr, worktree, log, out_dir, slug=slug,
                                  live=live, state_dir=state_dir, plan=plan)

        phase2_merge_danger = None   # MergeDanger this run's Phase 2 injected; None on the clean-tree rerun
        # Writer inputs (backlog#2386, #2537): the pr-copy prompt, scope notes and
        # how-to-revert describe this branch only. res.classification and merge-danger
        # below keep the master cls / diff, because condition (18) floors on that diff.
        copy_rb, copy_cls, copy_files, copy_diff = _copy_inputs(git, cls, files, diff, log)
        copy, copy_degraded = _pr_copy(llm, git, gh, fixture, slug, copy_cls, plan, log,
                                       files=copy_files, diff_body=copy_diff)
        summary, stripped = strip_manual_testing_section(copy["summary_md"])
        copy["summary_md"] = indent_example_manual_headings(summary)
        if stripped:
            log("phase2: stripped model-authored Manual Testing section from PR copy")
        if len(copy_cls.filtered_diff) > llm_calls.PR_COPY_DIFF_CAP:
            copy["summary_md"], hedges = strip_truncation_hedge(copy["summary_md"])
            if hedges:
                log(f"phase2: dropped {hedges} truncated-diff sentence(s) from PR copy")
        copy["summary_md"], qualified = qualify_backlog_refs(copy["summary_md"])
        if qualified:
            log(f"phase2: qualified {qualified} bare backlog ref(s) as {BACKLOG_REPO}#N")
        copy["commit_subject"] = schemas.coerce_commit_subject(copy["commit_subject"], copy_cls)
        check = _mechanical_body_pass(git, gh, copy, copy_degraded, log, worktree=worktree,
                                      diff=None if copy_rb == MASTER_REVIEW_BASE else copy_diff)
        if copy["summary_md"] and check.get("corrected_body"):
            copy["summary_md"] = check["corrected_body"]
        copy["summary_md"] = plain_summary(copy["summary_md"] or "")
        # Stacked: a file only the parent changed must not mark a child phase delivered
        # (backlog#2748). Body section only; conformance.check keeps the master list.
        # Not copy_files: it drops the old path of a rename.
        residual_files = (conf_files if copy_rb == MASTER_REVIEW_BASE
                          else git.conformance_files(copy_rb.ref))
        _inject_residual_phases(copy, plan, residual_files, log)
        log("phase2: starting scope check")
        _inject_scope_notes(copy, plan, copy_files, copy_diff, copy["summary_md"], log)
        _md_sd = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
        _inject_merge_danger(copy, worktree, diff, log, state_dir=_md_sd, slug=slug)
        phase2_merge_danger = _phase2_merge_danger_of(copy["summary_md"])
        _inject_how_to_revert(copy, copy_diff, log)
        log("phase2: starting commit ADR gate")
        _commit_with_adr_draft(git, log, "phase2", llm=llm, worktree=worktree,
                               out_dir=out_dir, res=res)
        log("phase2: starting commit (pre-commit hook)")
        sha = _commit_with_gate_fix(
            git, worktree, f"{copy['commit_subject']}\n\n{copy['summary_md']}", log,
            llm=llm, res=res)
        rebase_line = f"REBASE=not run ({mode} mode)"
        if live:
            sha, rebase_line = _phase2_rebase(git, res, log)
            if _shipped_before_rebase(res, git, gh, log):
                return _finish(res, out_dir)
        res.meta_checks_ok = run_meta_checks_local(
            git, worktree or "", "origin/master", log, live=live,
            failures_out=res.meta_check_failures,
            llm=llm)
        if live:
            sha = git.head()  # refresh — remediation may have committed and moved HEAD
        pr_known = gh.pr_number() if (live and gh.pr_exists()) else None
        pushed = _push_with_gate_fix(git, log, "phase2", llm=llm, worktree=worktree,
                                     out_dir=out_dir, res=res, pr=pr_known, gh=gh)
        if pushed:
            sha = pushed
        if gh.pr_exists():
            pr = gh.pr_number()
            log(f"phase2: PR #{pr} exists — updated head to {sha or '(clean)'}")
        else:
            create_body = copy["summary_md"] or ""
            create_body = _apply_backlog_closes(create_body, plan, log)
            create_body = _upsert_no_adr_markers(create_body, plan)
            create_body = upsert_close_calls(create_body, render_close_calls(plan.close_calls) if plan.found else "")
            _owner = "" if plan.found else owner_intent.pr_section(res.slug)
            create_body = owner_intent.upsert_owner_request(create_body, _owner)
            create_body = upsert_gate_fix(create_body, render_gate_fix(res.gate_fix))
            # A stacked branch opens against its declared parent, so its diff stays its own.
            pr_base = _merge_target(git).removeprefix("origin/")
            pr = gh.pr_create(copy["title"], create_body, pr_base)
            log(f"phase2: pr_create intent recorded (title={copy['title']!r})")
        res.pr_number = pr
        state.checkpoint("pr-open", res)
        if live and pr and sha:
            bg_ci = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                                   verify_head=True)
            if bg_ci is not None and getattr(bg_ci, "status", "") == "diverged":
                _fail_closed_on_phase2_watch(log, bg_ci, sha)
            if bg_ci is not None and getattr(bg_ci, "sha", sha) != sha:
                log(f"phase2: remote head moved to {bg_ci.sha[:8]} (tree-equivalent); "
                    "worktree synced, CI watch re-keyed")
                sha = bg_ci.sha
            if bg_ci is not None:
                log(f"phase2: background CI watch started for {sha[:8]} "
                    f"-> {os.path.basename(bg_ci.path)}")
        _post_status_label(gh, pr)
        meta = gh.pr_meta() or {"number": pr, "title": copy["title"], "body": copy["summary_md"]}

        # Phase 4.5 snapshot: thread ids that exist BEFORE this run posts anything.
        # Empty on any failure = Phase 4.5 acts on nothing.
        cycle_since = outcome_log.now_stamp()  # outcome events at or after this belong to this run
        t_snap = time.monotonic()
        pre_posting_ids = gh.pr_thread_ids(pr)
        log(f"phase4.5 snapshot: {len(pre_posting_ids)} pre-existing thread(s) "
            f"in {time.monotonic() - t_snap:.2f}s")

        # ---- Phase 4.5: pre-existing trusted review threads --------------
        # Runs first, so Phase 5, 5.0 and 5.5 all read the fixed tree.
        # Never blocks the run: only gate-path-edit, secret-scan, push-failed and
        # remote-unreachable propagate.
        head_before_45 = git.head()
        res.thread_ingestion = _run_thread_ingestion_phase(
            gh, llm, git, worktree, pr, pre_posting_ids, out_dir, log, res,
            outcome_log_path=os.path.join(_state_dir(out_dir, live, state_dir), outcome_log.LOG_BASENAME))
        if git.head() != head_before_45:
            sha = git.head()
            files = git.changed_files()
            conf_files = git.conformance_files()
            diff = git.diff_vs_base()
            meta = gh.pr_meta() or meta
        # The jsb-native half of a PR is proved by that repo's own test job (ADR-0357).
        if pr and (isinstance(git, LiveGit) or "jsb_proof" in (fixture or {})):
            res.jsb_proof = _jsb_proof_check(gh, plan, worktree, log)
        # ---- Phase 5.0-pre: write plan-promised tests/files Phase 5.0 would report MISSING ----
        # No handoff marker here: only the
        # final 5.0 pass writes it, so the fixer's report can never clear condition (3).
        confix_items = _conformance_items_pre_verify(plan, conf_files, diff, gh, meta, git)
        res.conformance_fix = conformance_fix.remediate_missing(
            llm, git, plan, worktree, out_dir, confix_items,
            commit=lambda msg: _commit_with_gate_fix(
                git, worktree, msg, log, phase="phase5.0-fix", llm=llm, res=res, ledger=True),
            push=lambda: _push_with_gate_fix(git, log, "phase5.0-fix", llm=llm,
                                             worktree=worktree, out_dir=out_dir,
                                             res=res, gh=gh,
                                             pr=(pr if isinstance(git, LiveGit) else None)),
            log=log)
        if res.conformance_fix.get("sha"):
            sha = git.head()
            files = git.changed_files()
            conf_files = git.conformance_files()
            diff = git.diff_vs_base()
            meta = gh.pr_meta() or meta
            cls = classify(files, diff, git.modified_files())
            res.classification = cls
            after = _conformance_items_pre_verify(plan, conf_files, diff, gh, meta, git)
            res.conformance_fix["still_missing"] = after
            res.conformance_fix["resolved"] = [i for i in confix_items if i not in after]
            log(f"phase5.0-fix: re-check resolved={len(res.conformance_fix['resolved'])} "
                f"still_missing={after or 'none'}")
        rbase = _review_base(git, log, "slim-review")
        if live:
            res.run_id = os.path.basename(os.path.normpath(out_dir))

        # ---- Phase 5 + 5.0: verify + conformance -----------------------
        tracks = verifier.run(cls)
        phase5 = aggregate(tracks)
        timing = timing_log_line(tracks, getattr(verifier, "last_wall_seconds", None))
        if timing:
            log(timing)
        res.phase5 = phase5
        log(tracks_log_line(tracks, phase5))
        for line in fail_log_lines(tracks):
            log(line)
        resolutions: dict[str, str] = {}
        unresolved = conformance.check(plan, conf_files, diff, phase5_status=phase5,
                                       resolutions=resolutions,
                                       pr_body=gh.pr_body() or meta.get("body", ""),
                                       read_file=git.read_worktree_file)
        res.unresolved_conformance = unresolved
        _write_conformance_handoff(out_dir, unresolved)
        log(f"phase5.0 conformance: {unresolved or 'clean'}"
            + (f" resolved={resolutions}" if resolutions else ""))

        # ---- Phase 6: manual-testing clearance ------------------------
        body = gh.pr_body() or meta.get("body", "")
        clearance, render_failed, open_outside = manual_testing_state(body)
        # A failed render reads HELD. When the raw body has no Manual Testing heading
        # outside a fence or HTML block,
        # Phase 6 still writes the section so the plan's manual rows reach the PR, and
        # the state stays HELD: nothing clears on a body GitHub did not render.
        write_section = clearance == "UNKNOWN" or (
            render_failed and not first_unhidden(manual_html.RAW_HEADING_RE, body))
        if write_section:
            if plan.found and not plan.truly_manual_rows:
                # Zero executable rows is a static-only plan: claiming automated coverage
                # would be false (.claude/rules/pr-body-test-claim.md). `== 0`, never
                # falsiness: None means no matrix was parsed, and that keeps the covered
                # sentinel because the static text asserts a matrix exists.
                static = plan.has_matrix and plan.executable_row_count == 0
                sentinel = MANUAL_TESTING_SENTINEL_STATIC if static else MANUAL_TESTING_SENTINEL
                body += f"\n\n## Manual Testing\n\n{sentinel}\n"
                clearance = "CLEARED"
                if static:
                    log("phase6: plan matrix has zero executable rows — static sentinel appended (CLEARED)")
                else:
                    log("phase6: plan matrix fully automated — sentinel appended (CLEARED)")
            elif plan.found:
                surviving_rows = _recheck_manual_rows(llm, probe, plan, cls, log, res)
                if not surviving_rows:
                    body += f"\n\n## Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
                    clearance = "CLEARED"
                    log(f"phase6: all {len(plan.truly_manual_rows)} truly-manual rows demoted — CLEARED")
                else:
                    body += ("\n\n## Manual Testing\n\n"
                             + manual_rows.render_rows(surviving_rows) + "\n")
                    clearance = "HELD"
                    log(f"phase6: {len(surviving_rows)} truly-manual plan rows — HELD")
            else:
                # plan-blind: bounded classification decides whether human judgment is needed
                items = llm.call("manual-classify", "haiku",
                                 llm_calls.manual_classify_prompt(
                                     "(no section; classify from diff summary whether any "
                                     "human-judgment verification is required)", cls),
                                 schemas.validate_manual_classification)
                manual = [i for i in items if i["category"] == "truly-manual"]
                if manual:
                    body += ("\n\n## Manual Testing\n\n"
                             + "\n".join(f"- [ ] {i['step']}" for i in manual) + "\n")
                    clearance = "HELD"
                else:
                    body += f"\n\n## Manual Testing\n\n{MANUAL_TESTING_SENTINEL}\n"
                    clearance = "CLEARED"
                log(f"phase6 (plan-blind): {len(manual)} truly-manual steps -> {clearance}")
            # The section just written says nothing about a box the author left open
            # elsewhere, whatever heading it sits under. The posted body reads HELD too.
            if open_outside and clearance == "CLEARED":
                clearance = "HELD"
                log(f"phase6: {open_outside} open box(es) outside Manual Testing — state kept HELD")
            if render_failed:
                clearance = "HELD"
                log("phase6: render failed — Manual Testing section written, state kept HELD")
        else:
            log(f"phase6: PR body already carries clearance state {clearance}")
        # The upserts that follow (strip_change_blocks, gate_backtest) share one
        # pr_edit_body call.
        body = upsert_outcome_line(body, plan.outcome_line if plan.found else None,
                                   plan.proof_line if plan.found else None,
                                   jsb_proof.marker_lines(_slim_plan_text(plan))
                                   if plan.found else None)
        body = upsert_close_calls(body, render_close_calls(plan.close_calls) if plan.found else "")
        # Every pass (idempotent), so a fixer rewrite or an older body is repaired;
        # outside the clearance == "UNKNOWN" branch on purpose.
        body = upsert_after_merge(
            body, render_after_merge_block(
                plan.post_merge_rows,
                steps_dir=os.path.join(worktree or ".", "bin", "post-merge-steps")) if plan.found else "")
        # Remove blocks left by older harness runs: the plan's merge question,
        # reviewer-verification, and files-changed/tests-changed.
        body = upsert_manual_confirmation(body, "")
        body = upsert_reviewer_verification(body, "")
        body = strip_change_blocks(body)
        _gb = gate_backtest_result(worktree or ".", diff, pr=pr, live=live,
                                   fixture=fixture, log=log)
        if _gb.block:
            body = upsert_gate_backtest(body, _gb.block)
        body = _apply_backlog_closes(body, plan, log)
        body = _upsert_no_adr_markers(body, plan)
        _gate_fix_block = render_gate_fix(res.gate_fix)
        if _gate_fix_block:   # never strips a block an earlier run published
            body = upsert_gate_fix(body, _gate_fix_block)
        _md_sd = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
        _owner = "" if plan.found else owner_intent.pr_section(res.slug)
        body = owner_intent.upsert_owner_request(body, _owner)
        body = _merge_danger_body(body, worktree, diff, log, "phase6", state_dir=_md_sd, slug=slug)
        gh.pr_edit_body(pr, body)
        _check_backlog_closes(gh, pr, plan, log, res=res)
        _sweep_out_of_scope(gh, pr, plan, slug, log)

        # ---- Slim review: one read-only Opus seat; an important finding holds arming --
        master_sha = _master_sha(worktree)
        if pr:
            # Sticky anchors, pinned before the seat reads the diff. A later same-run push
            # leaves the recorded tree behind HEAD, so review-owed reports review owed.
            review_diff = diff if rbase.parent is None else git.diff_vs_base(rbase.ref)
            plan_hash = _plan_hash(plan)
            diff_id = fidelity.diff_patch_id(review_diff)
            _own_diff = getattr(git, "own_change_diff", None)
            try:
                own_id = fidelity.own_change_id(_own_diff()) if callable(_own_diff) else ""
            except Exception:
                own_id = ""   # fail closed: an unreadable own-change diff never carries
            reviewed_tree = git.head_tree()
            anchors = {"reviewed_tree": reviewed_tree, "diff_id": diff_id,
                       "own_id": own_id, "plan_hash": plan_hash}
            harness_checks = jsb_proof.harness_section(res.jsb_proof)
            # A refire with identical inputs reuses the earlier clean review (backlog#2239).
            # Any doubt returns None and the seat runs.
            fingerprint = slim_reuse.fingerprint(git.branch(), harness_checks)
            prior_review, no_reuse = slim_reuse.reusable(state.slim_review, pr, anchors,
                                                         fingerprint)
            if prior_review is not None:
                res.slim_review = prior_review
                log(f"slim-review: reused the clean review from {prior_review['reused_from']}; "
                    "no seat call")
            else:
                log(f"slim-review: running the seat ({no_reuse})")
                try:
                    res.slim_review = slim_review.run(
                        llm, worktree or ".", review_diff, _slim_plan_text(plan), pr,
                        (meta or {}).get("title", "") or copy["title"], body, git.branch(), log,
                        harness_checks=harness_checks)
                except HarnessError as e:
                    # The run stops on a usage limit or an expired login. An earlier run's arm
                    # must not merge the commits Phase 2 just pushed, which no seat has read.
                    if e.kind in slim_review.TERMINAL_KINDS:
                        try:
                            gh.pr_disable_auto_merge(pr)
                        except Exception as exc_:  # noqa: BLE001 - the terminal error still stands
                            log(f"slim-review: disarm before stop FAILED ({type(exc_).__name__})")
                    raise
                # Snapshot before apply_hold and before any delta review edits the record.
                # A held or degraded review stores None and clears the older entry.
                fresh = slim_reuse.entry(res.slim_review, pr, anchors, fingerprint, out_dir)
                state.slim_review = fresh
            # After the seat replied, so the seat cannot drop the finding.
            res.slim_review = jsb_proof.apply_hold(res.slim_review, res.jsb_proof)
            log(f"slim-review: verdict={res.slim_review.get('verdict')} "
                f"important={len(res.slim_review.get('important') or ())} "
                f"nits={len(res.slim_review.get('nits') or ())} "
                f"degraded={res.slim_review.get('degraded') or 'no'}")
            try:
                res.slim_review["head"] = git.head()
            except Exception as exc_:  # an unknown head makes every arm site hold
                log(f"slim-review: reviewed head unknown ({type(exc_).__name__})")
            res.slim_review["anchors"] = dict(anchors)
            state.checkpoint("slim_review", res)
            _write_slim_done_marker(pr, res.slim_review, log)

        # Cycle marker: a run that logged no phase4.5 outcome still counts as one review cycle.
        outcome_log.record_cycle_marker(
            os.path.join(_state_dir(out_dir, live, state_dir), outcome_log.LOG_BASENAME),
            pr, cycle_since, log, pipeline="harness")

        def _evaluate_arm(log_suffix=""):
            # Phases 6.7..6.5 as one unit.
            nonlocal sha, bg_ci
            # ---- Phase 6.7: manual-testing execution ----------------------
            # Runs after remediation so the probed tree is the tree that will merge,
            # and before ArmInputs so a tick reaches condition (1) this run.
            mt = manual_testing.run(
                pr=pr, worktree=worktree, body=gh.pr_body() or body,
                gh=gh, probe=probe, show_blob=manual_testing.show_blob_for(worktree),
                master_sha=master_sha, head_tree=git.head_tree,
                live=live, log=log,
            )
            if mt.ran:
                res.manual_testing = mt.to_dict()
            if not mt.ran:
                log(f"phase6.7: skipped ({mt.skipped_reason})")
            else:
                log(f"phase6.7: bringup={mt.bringup} rows={len(mt.rows)} "
                    f"ticked={len(mt.ticked)} all_ticked={mt.all_ticked}"
                    + (f" errors={';'.join(mt.errors)}" if mt.errors else ""))

            # ---- Phase 6.5: arming ----------------------------------------
            # Condition (15): snapshot any checks already in the fail bucket before
            # arming. Fail-open: any exception falls back to [] so the run continues.
            # bg_ci.failed is only populated once _write_outcome fires (usually after
            # Phase 7 has already started), so it is typically empty at arm time; the
            # fresh probe is therefore always run in addition to the background result.
            if live and pr and sha and worktree and os.path.isdir(worktree):
                sha, bg_ci = _reconcile_before_arm(git, log, gh, worktree, pr, sha,
                                                   bg_ci, out_dir,
                                                   stacked_restarts=stacked_restarts)
            _failed_checks: list[str] = []
            if live and pr:
                try:
                    _bg_failed = (list(bg_ci.failed)
                                  if bg_ci is not None and bg_ci.done.is_set()
                                  and bg_ci.status == "failure"
                                  else [])
                    _probe_failed = ciwatch.probe_failed_checks(worktree, pr)
                    _failed_checks = sorted(set(_bg_failed + _probe_failed))
                except Exception as _e:
                    log(f"phase6.5: red-ci-check probe error — {_e}")
            # condition (16) inputs: pre-push flag and post-pr run
            _mc_flag = meta_checks_flag_path(git.branch(), META_CHECKS_TMP_DIR)
            if live and pr:
                _mc_argv = [os.path.join(worktree or "", "bin", "run-meta-checks-local"),
                            "--stage", "post-pr", "--pr", str(pr)]
                try:
                    _mc_proc = subprocess.run(_mc_argv, cwd=worktree, capture_output=True, text=True)
                    _mc_post_rc = _mc_proc.returncode
                except OSError:
                    _mc_post_rc = 2
            else:
                _mc_post_rc = int((fixture or {}).get("meta_checks_post_rc", 0))
            _mc_status = meta_checks_clearance(_mc_flag, _mc_post_rc)
            _gb = gate_backtest_result(worktree or ".", git.diff_vs_base(), pr=pr, live=live,
                                       fixture=fixture, log=log)
            plan_checks_holding = _plan_checks_step(gh, plan, worktree, pr, live, log, fixture)
            plan_checks_holding = plan_guard.merge_holds(
                plan_checks_holding, _plan_guard_sync(llm, git, plan, log, **guard_kw))
            _arm_body = gh.pr_body() or body
            if live and pr:
                _md_sd = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
                _arm_body = _retry_merge_danger(gh, pr, _arm_body, phase2_merge_danger, worktree,
                                                git.diff_vs_base(), log, res,
                                                state_dir=_md_sd, slug=slug)
            inputs = ArmInputs(
                pr_body=_arm_body, pr_title=meta.get("title", copy["title"]),
                pr_labels=gh.pr_labels(), classification=cls,
                ui_paths=git.conformance_files(),
                unresolved_conformance=unresolved, phase5_status=phase5,
                exec_mutations_holding=(),
                exec_mutations_tree_suspect=False,
                plan_checks_holding=plan_checks_holding,
                conformance_fix_note=conformance_fix.hold_note(res.conformance_fix),
                headless=headless,
                golden_change=getattr(plan, "golden_change", ""),
                legacy_golden_token=getattr(plan, "legacy_golden_token", ""),
                # conformance_files() lists both sides of a rename, so each must pass the allowlist.
                trace_pinned_evidence=trace_pinned.arm_input_value(worktree, git.branch(), git.conformance_files()),
                parity_lane=parity_lane.arm_input_value(worktree, git.branch(), git.conformance_files),
                branch=git.branch(),
                dep_state_lookup=lambda n: gh.pr_state(n),
                # The slim seat's terminal word; "" means the seat did not run.
                review_terminal=_slim_terminal(res),
                current_tree=git.head_tree(),   # read here, after every commit this run makes
                unresolved_findings=gh.unresolved_findings(pr) if live else [],
                conflict_resolved=(os.path.exists(conflict_flag_path(git.branch())) if live
                                   else bool((fixture or {}).get("conflict_resolved", False))),
                conflict_verdict=(conflict_verdict_for(git.branch()) if live
                                  else (fixture or {}).get("conflict_verdict")),
                plan_slug_drift=plan.slug_drift,
                failed_checks=_failed_checks,
                aggregator_required=(gh.aggregator_required(AGGREGATOR_CONTEXT) if live
                                     else bool((fixture or {}).get("aggregator_required", False))),
                meta_checks_status=_mc_status,
                gate_backtest_status=_gb.status,
                gate_backtest_reason=_gb.reason,
                merge_danger_state=_arm_merge_danger_state(_arm_body, worktree,
                                                           git.diff_vs_base(), log),
                retried_stages=sorted(res.retries),
            )
            if not live and (fixture or {}).get("current_tree"):
                # replay-only seam, the checks_outcome pattern: live mode never reads it
                inputs.current_tree = fixture["current_tree"]
            if not live and (fixture or {}).get("red_ci_checks") is not None:
                # replay-only seam for condition (15): live mode never reads this path
                inputs.failed_checks = sorted(set((fixture or {}).get("red_ci_checks") or []))
            decision = evaluate(inputs)
            res.arm = decision
            for c in decision.conditions:
                if c.warning:
                    log(f"phase6.5 WARNING ({c.name}): {c.warning}")
            log("phase6.5: " + ("ARMED" if decision.armed else
                                "HELD — " + "; ".join(f"({c.number}) {c.reason or c.name}"
                                                      for c in decision.holds)) + log_suffix)
            return {"inputs": inputs, "decision": decision, "mc_flag": _mc_flag}

        _arm = _evaluate_arm()
        inputs, decision, _mc_flag = _arm["inputs"], _arm["decision"], _arm["mc_flag"]
        # Sticky anchors come from the slim seat: reviewed tree, diff id, plan hash.
        fid = dict((res.slim_review or {}).get("anchors") or {})
        _post_sticky = None   # bound below when a PR exists; Phase 7's re-arm re-posts through it
        # Review any commit past the seat's head BEFORE the sticky goes up, so its slim
        # hold line never vouches for a head the seat has not seen.
        slim_ = _slim_state(git, gh, llm, worktree, plan, res, pr, log) if pr else None
        if pr:
            # Posted BEFORE arming on purpose: `--auto` merges immediately when the checks
            # are already green, and merge-digest-notify.yml reads the last marker comment
            # at merge time. A comment posted after the merge would arrive too late.
            ci_line = ("CI: local verification "
                       f"{getattr(res.phase5, 'value', res.phase5)}; "
                       "GitHub checks are watched after this comment")
            def _post_sticky(decision_, ci_line_, phase_label):
                # The prior sticky carries the conflict-report section forward when the
                # local record is gone. A failed read only loses that recovery path.
                prior_body_ = None
                if live:
                    try:
                        prior_body_ = gh.pr_sticky_body(pr)
                    except Exception:
                        prior_body_ = None
                sticky_ = fidelity.compose_sticky(
                    rebase_line, ci_line_, fid, decision_,
                    fidelity.slim_digest_rows(res.slim_review or None, res.gate_fix,
                                              res.conformance_fix), "",
                    _slim_terminal(res) or "NOT READY — the slim review did not run",
                    diff_id=fid.get("diff_id", ""), plan_hash=fid.get("plan_hash", ""),
                    own_id=fid.get("own_id", ""),
                    reused_from=res.reused_from,
                    conflict_section=_conflict_report_section(
                        git, worktree, prior_body_),
                    posted_at=time.strftime("%Y-%m-%d %H:%M:%S %Z"),
                    slim=res.slim_review or None,
                    review_key=_sticky_review_key(gh, pr, fid.get("reviewed_tree"), log))
                try:
                    cid_ = _write_sticky(gh, pr, sticky_, log)
                except (HarnessError, OSError, subprocess.SubprocessError):
                    cid_ = ""
                res.sticky_comment_id = cid_ or None
                if not cid_:
                    # Arming is deliberately UNCHANGED by a failed post: the skill's own post is
                    # `|| true`, and a new hold here would change condition semantics.
                    res.sticky_error = "sticky-post-failed"
                    log(f"{phase_label}: sticky verdict comment not confirmed")
                return sticky_
            sticky = _post_sticky(decision, ci_line, "phase6.5")
            _upsert_pr_body_digest(
                gh, pr, res.slim_review or None,
                fidelity.slim_digest_rows(res.slim_review or None, res.gate_fix,
                                          res.conformance_fix), fid, log)
            # Review-owed decision: AFTER the sticky post (the script reads the body this
            # run composed and the tree it ends on) and BEFORE arming. Arming now waits
            # for the /pr-review done marker on the current tree (harness/review_done.py),
            # so the /pr-review runner arms the PR from its tail (`--review-done-settle`).
            # bin/review-late-push-starter starts that review once CI is green and this
            # run's label is off the PR.
            canned_ro = (fixture or {}).get("review_owed") if not live else None
            if isinstance(canned_ro, dict) and canned_ro.get("verdict"):
                # replay-only seam, the checks_outcome pattern: live mode never reads it
                ro = dict(canned_ro)
            elif live:
                ro = _live_review_owed(gh, pr, worktree, master_sha, sticky,
                                       inputs.current_tree, out_dir, log)
            else:
                ro = fidelity.fire_review_owed(worktree, master_sha, pr, sticky,
                                               inputs.current_tree, out_dir,
                                               live=False, log=log)
            res.review_owed = ro
            log(f"phase6.5 review-owed: {ro.get('verdict')} ({ro.get('reason')})"
                + (f"; {ro['command']}" if ro.get("command") else ""))
        if live and pr:
            _file_unfixed_findings(gh, res, inputs, pr, log)
            _write_golden_change_line(gh, git, inputs, pr, log)
        if pr:
            # Arm only when the slim reviewer passes the current head. `decision` stays an
            # advisory record: required CI checks (and human-signoff for a UI diff) decide
            # the merge. `slim_` was settled above.
            _arm_open_pr(gh, pr, log, verdict=_slim_terminal(res), source="slim-review",
                         slim=slim_)
            if slim_["held"] and res.slim_review:
                _dm(slim_review.dm_text(res.slim_review, pr))
        state.checkpoint("arm", res)

        # ---- Phase 7/8: CI watch + confirm -----------------------------
        res.ci_head = sha or None
        if mode == "replay":
            fx_ci = (fixture or {}).get("checks_outcome")
            outcome = (ciwatch.CiOutcome(fx_ci["exit"], fx_ci.get("failed", []))
                       if fx_ci else ciwatch.derive_from_trace((fixture or {}).get("ci")))
        elif live and pr:
            _log_ci_wait(log, sha, bg_ci)
            outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg_ci,
                                             verify_head=True,
                                             allow_stacked_child=(stacked_restarts == 0))
            if outcome.stacked_child is not None:
                _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, prior_sha=sha, bg_ci=bg_ci)
            if outcome.diverged:
                _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence,
                                           disarm=True, kind=outcome.error_kind)
            if outcome.head_sha and outcome.head_sha != sha:
                log(f"phase7: CI re-keyed to remote head {outcome.head_sha[:8]}")
                sha = outcome.head_sha
                res.ci_head = sha
        else:
            outcome = ciwatch.CiOutcome(-1, [], "isolated mode: no live PR, CI not watched")
        res.ci_outcome = {0: "green", 8: "failed"}.get(outcome.exit_code, "indeterminate")
        res.final_pr_state = gh.pr_state() if (mode == "replay" or live) else "N/A"
        log(f"phase7 ci: exit={outcome.exit_code} failed={outcome.failed} ({outcome.evidence})")

        # Phase 7 fix loop: runs after Phase 6.5 arming has executed. `_ci_fix_loop` never
        # reads or writes `decision`. Its `before_push` hook disarms the PR, so nothing
        # merges between a fix push and its CI run. `_rearm_after_ci_fix` re-arms it, and
        # `_arm_open_pr` re-arms a run whose fix loop ends red. `_rearm_after_ci_fix`
        # is the only place Phase 7 may replace `decision`. Replay enters only when the fixture scripts the
        # re-watches, so every legacy red-CI fixture keeps its pass-through.
        fix_loop_ran = False
        fix_enabled = ("ci_fix_rewatch" in (fixture or {}) if mode == "replay"
                       else bool(live and pr))
        fix_push_disarmed: list[bool] = []

        def _disarm_before_fix_push() -> None:
            if pr and not fix_push_disarmed and _disarm_for_push(gh, pr, log):
                fix_push_disarmed.append(True)

        if fix_enabled and outcome.exit_code == 8:
            sha, outcome = _ci_fix_loop(git, gh, llm, log, res, worktree=worktree, pr=pr,
                                        sha=sha, outcome=outcome, out_dir=out_dir,
                                        mode=mode, fixture=fixture,
                                        run_started=run_started,
                                        md_state_dir=(_state_dir(out_dir, live, state_dir)
                                                      if (live or state_dir is not None) else None),
                                        slug=slug,
                                        diff_base=None if rbase.parent is None else rbase.ref,
                                        before_push=_disarm_before_fix_push,
                                        stacked_restarts=stacked_restarts)
            _plan_guard_sync(llm, git, plan, log, **guard_kw)
            res.ci_head = sha or None
            res.ci_outcome = {0: "green", 8: "failed"}.get(outcome.exit_code,
                                                           "indeterminate")
            log(f"phase7 ci(after fix loop): exit={outcome.exit_code} "
                f"failed={outcome.failed}")
            fix_loop_ran = True

        if fix_loop_ran and outcome.exit_code == 0 and pr:
            decision = _rearm_after_ci_fix(
                git, gh, llm, log, res, state,
                _with_plan_guard_holds(inputs, _plan_guard_sync(llm, git, plan, log, **guard_kw)),
                decision, outcome,
                worktree=worktree, pr=pr, sha=sha, live=live, fixture=fixture,
                out_dir=out_dir, state_dir=_state_dir(out_dir, live, state_dir), slug=slug,
                flag=_mc_flag, post_sticky=_post_sticky, plan=plan, master_sha=master_sha)

        if _should_resolve_behind(live, pr, decision, outcome):
            sha, outcome = _resolve_behind(git, gh, log, res, worktree, pr, sha,
                                           outcome, out_dir,
                                           run_started=run_started,
                                           stacked_restarts=stacked_restarts)
            res.ci_head = sha or None
            res.ci_outcome = {0: "green", 8: "failed"}.get(outcome.exit_code,
                                                           "indeterminate")

        # Final arm: only when the slim reviewer passes the current head. A held PR ends
        # SHIPPED_HELD.
        slim_final = _slim_state(git, gh, llm, worktree, plan, res, pr, log)
        arm_ok = _arm_open_pr(gh, pr, log, verdict=_slim_terminal(res), source="slim-review",
                              slim=slim_final)
        res.terminal = _compute_terminal(res, bool(pr) and arm_ok)

        # ---- Phase 10: preview environment ------------------------------
        log("phase10: preview environment skipped — headless harness")
    except StackedChildAdopted as sc:
        _record_stacked_child(res, sc)
    except HarnessError as e:
        merged = _already_shipped(e, git, gh, log)
        if merged is not None:
            res.terminal = TerminalState.ALREADY_SHIPPED
            res.pr_number = int(merged["number"])
            res.final_pr_state = "MERGED"
            why = merged.get("why") or "diff vs origin/master is empty"
            log(f"already-shipped: {why} and PR #{res.pr_number} is MERGED; "
                f"suppressing {e.kind} ({cut_output(e.detail, 120)})")
        else:
            res.terminal = TerminalState.FAILED
            res.error = f"{e.kind}: {e.detail}"
            res.error_kind = e.kind
            res.block_cause = getattr(e, "block_cause", None)
            _record_failure_context(res, e)
            log(f"FAILED: {res.error}")
    except usage_pause.UsagePause as p:
        res.terminal = TerminalState.FAILED
        res.error_kind = _classify_pause(p, llm, res, log)
        res.error = f"{res.error_kind}: {p.purpose}"
        log(f"PAUSED: {res.error}")
    finally:
        _plan_guard_hold_on_exit(llm, git, gh, res, plan, log, **guard_kw)
        state.checkpoint("terminal", res)
        # llm.close() removes the adapter's temp cwd; the restart pass reuses the same
        # adapter, so a pass that is about to restart must leave it in place.
        if _should_close_llm(defer_llm_close, res):
            _phase11_cleanup(llm, log)
        ciwatch.reap_background_watch(bg_ci)
    return _finish(res, out_dir)


# Phase 5.0's two conformance signals, written into the run dir beside result.json.
# Run-dir-keyed, NOT $PPID-keyed: the retired skill Phase 6.5 spelled them
# /tmp/...-$PPID, and no PID the harness could pick would match another process.
# No skill session reads these today; they stay as the run's audit trail.
# Two suites read these names back rather than
# hardcoding them, and that is what keeps every side in sync: the Python half in
# tests/test_post_plan_now_fallback.py and the shell half in
# bin/test-postplan-arm-conditions (harness_handoff_names). Renaming a constant here
# without updating both greps breaks them loudly, which is the intent.
CONFORMANCE_DONE_NAME = "conformance-done"
CONFORMANCE_BRIDGE_NAME = "missing-tests"


# --- Bounded push-retry and BEHIND-resolution helpers ------------------------
META_CHECK_OUTPUT_CAP = 6_000
_MAX_PUSH_RETRIES = 3

# A round failure is transient when running the same round again could plausibly
# succeed: the CLI died, the model returned nothing usable, or it made no edits.
# Everything else -- a rebase conflict, a spent push cap, a denied local gate, an edit
# to a gate-owning path -- is terminal by the complement rule, because a retry changes
# nothing about it. A failed push keeps its own raise and never reaches the taxonomy.
_TRANSIENT_ROUND_KINDS = ("llm-invalid-output", "llm-tooled-cli", "llm-tooled-empty")
_TRANSIENT_ROUND_REASONS = ("no-edits",)
_MAX_ROUND_RETRIES = 1
_NO_RETRY_GATE_CLASSES = ("adr", "stale-base")
_GATE_DENIAL_TAIL_CHARS = 2000

# A body-only round: the fixer answered the finding in the PR body with its own raw
# `gh pr edit` and committed nothing. That is real work, so it takes a truthy stand-in
# sha and flows through the same re-review path a committed round does. Neither string
# below belongs in _TRANSIENT_ROUND_REASONS -- re-running the same fixer against a
# finding it has already answered in the body just re-answers it.
BODY_ONLY_SHA = "body-only"
BODY_FETCH_FAILED_REASON = "body-fetch-failed"


def _body_signature(body: str | None) -> str:
    """The comparable part of a PR body: everything outside the files-changed and merge-digest blocks.

    Older harness runs wrote <!-- files-changed:begin -->..<!-- files-changed:end --> on every
    round, so that block churns whenever the diff grows and says nothing about whether
    the fixer touched the body. Strip it, then strip surrounding whitespace; what is
    left is the prose a human or an agent wrote. An unbalanced marker pair is left
    intact rather than guessed at -- the same bounds check strip_change_blocks uses.
    """
    return strip_runner_blocks(body).strip()


_MAX_BEHIND_RETRIES = 3
_DEP_CATCHUP_KEY = 9   # lost-work key outside the 1..3 push/BEHIND attempt keys
# Expected length of one BEHIND re-rebase pass (rebase, push, full CI watch).
# Observed CI runs 57-61 min; 3720s adds margin. This is a CI-length figure and
# is NOT derived from MAX_PP_SECS. The budget it is compared against is
# _CI_FIX_WALL_BUDGET_SECS (defined below; resolved at call time).
_BEHIND_CI_EXPECTED_SECS = 3720


def _retry_key(branch: str, attempt: int) -> str:
    return re.sub(r"[^A-Za-z0-9._-]", "-", f"postplan-{branch}-r{attempt}")


# Failure shapes that mean "the branch diff vs origin/master is empty". On their own they
# are lost work; with the branch's PR already MERGED they are a finished run.
_EMPTY_DIFF_MARKERS = ("diff vs origin/master is empty", "nothing was compared",
                       "No commits between")


def _already_shipped(e: HarnessError, git, gh, log) -> dict | None:
    """{"number", "url", "why"} of the merged PR when the branch's PR already merged
    what this run shipped, else None. Two proofs, each needing a merged PR:
    - an empty-diff failure whose live diff vs origin/master is itself empty;
    - a deleted remote branch whose merged PR head equals this run's lease. GitHub
      merged exactly what this run pushed (auto-merge landed mid-run), so any local
      commit past the lease is this run's own post-merge work, e.g. a moot CI fix.
    - phase7 saw this run's own PR MERGED before or during a ci-fix attempt.
    A foreign tip, a different merged head or an unprovable probe keeps the failure."""
    if e.kind == _PR_MERGED_MID_FIX:
        return getattr(e, "merged", None)
    lease = getattr(e, "deleted_lease", "")
    if e.kind == "remote-head-diverged" and lease:
        try:
            merged = gh.merged_pr()
        except Exception as exc:  # noqa: BLE001 - unknown means keep the original failure
            log(f"already-shipped: probe failed ({exc!r}); keeping {e.kind}")
            return None
        if merged and merged.get("head") == lease:
            return {**merged, "why": f"PR merged at lease {lease[:8]} before the run ended"}
        return None
    if e.kind not in ("lostwork-unproved", "gh"):
        return None
    if not any(m in (e.detail or "") for m in _EMPTY_DIFF_MARKERS):
        return None
    try:
        if git.diff_vs_base("origin/master").strip():
            return None
        return gh.merged_pr()
    except Exception as exc:  # noqa: BLE001 - unknown means keep the original failure
        log(f"already-shipped: probe failed ({exc!r}); keeping {e.kind}")
        return None


def _shipped_before_rebase(res, git, gh, log) -> bool:
    """True (terminal set) when the Phase 2 rebase left no diff vs origin/master.

    master already holds this branch's work: its PR squash-merged after the run's
    launcher checked for commits ahead and before this rebase. Pushing or opening a PR
    could add nothing, so the run ends clean before either. ALREADY_SHIPPED names the
    merged PR when the probe finds it; NOTHING_TO_SHIP covers a probe that finds none
    or fails (a GitHub rate limit, say)."""
    if git.diff_vs_base("origin/master").strip():
        return False
    try:
        merged = gh.merged_pr()
    except Exception as exc:  # noqa: BLE001 - an unknown PR still leaves nothing to ship
        log(f"already-shipped: merged-PR probe failed ({exc!r})")
        merged = None
    if merged and merged.get("number"):
        res.terminal = TerminalState.ALREADY_SHIPPED
        res.pr_number = int(merged["number"])
        res.final_pr_state = "MERGED"
        log(f"already-shipped: diff vs origin/master is empty after the rebase and "
            f"PR #{res.pr_number} is MERGED; no push, no PR")
    else:
        res.terminal = TerminalState.NOTHING_TO_SHIP
        log("phase2: diff vs origin/master is empty after the rebase; master already "
            "has this work, nothing to ship")
    return True


def _merge_target(git) -> str:
    """The ref post-plan merges in: the PR's declared base (Phase 1 merge_target).
    LiveGit and ReplayGit both define it (pinned by test_adapters_define_merge_target);
    only hand-rolled test fakes lack it and keep today's origin/master."""
    resolver = getattr(git, "merge_target", None)
    return resolver() if resolver is not None else "origin/master"


def _refresh_and_reprove(git, log, phase: str, attempt: int) -> None:
    """Fetch remote tip, rebase, and re-prove no work was lost. Never pushes."""
    key = _retry_key(git.branch(), attempt)
    if not git.capture_lostwork_pre(key):
        raise HarnessError("lostwork-unproved",
                           f"{phase}: diff vs origin/master is empty before re-rebase")
    base = _merge_target(git)
    git.fetch_base(base)
    git.rebase_onto(base)
    ok, evidence = git.prove_lostwork(key)
    if not ok:
        raise HarnessError("lostwork-unproved",
                           f"{phase}: lost-work proof failed after re-rebase {attempt}: {evidence}")
    log(f"{phase}: re-rebase {attempt} TREE-EQUIVALENT at {git.head()[:8]}")


def _lease_snapshot(git, *, run_git=None):
    """(remote, branch, lease, pre_rebase_head) for a LiveGit push, else None.
    Must be taken BEFORE _refresh_and_reprove rewrites HEAD."""
    if not isinstance(git, LiveGit) or not git.push_remote:
        return None
    branch = git.branch()
    lease = gitutil.tracking_sha(branch, git.worktree, run_git=run_git,
                                 remote=git.push_remote)
    return git.push_remote, branch, lease, git.head()


def _reclaim_stale_lease(git, log, phase: str, snap, *, run_git=None) -> None:
    """Stale lease: refs/remotes/<remote>/<branch> no longer matches the remote.
    Probe the live tip and adopt it as the lease only when it carries no work this
    worktree lacks; otherwise fail closed. Runs AFTER _refresh_and_reprove so the
    ownership arms read a fresh origin/master. Never pushes."""
    remote, branch, lease, pre_head = snap
    ok, tip = gitutil.probe_remote_tip(remote, branch, git.worktree, run_git=run_git)
    if not ok:
        log(f"{phase}: could not probe {remote}/{branch}; keeping lease "
            f"{lease[:8] or 'none'}")
        return
    if tip == lease:
        log(f"{phase}: {remote}/{branch} still at lease {lease[:8] or 'none'}; "
            "rejection was not remote movement")
        return
    if not tip:
        _fail_closed_on_divergence(
            None, log, None, phase,
            f"{remote}/{branch} was deleted (lease {lease[:8]}); refusing to recreate it",
            disarm=False, deleted_lease=lease)
    errors: list[str] = []
    # The ownership helpers fetch the live tip into the tracking ref before it is checked.
    # A SIGTERM in that window must not list the tip's commits as this run's.
    held = gitutil.hold_prior_heads(git.worktree, pre_head, lease, run_git=run_git)
    why = gitutil.owned_remote_tip(lease, pre_head, tip, git.worktree, run_git=run_git, errors=errors)
    if not why:
        # the ownership helpers' `git fetch origin` may have moved the tracking ref to
        # the foreign tip; put it back before failing closed
        if gitutil.restore_tracking_ref(remote, branch, lease, git.worktree, run_git=run_git):
            gitutil.settle_prior_heads(git.worktree, held)
        evidence = (f"could not check remote head {tip[:8]} against lease {lease[:8] or 'none'} "
                    f"and local {pre_head[:8]}: {errors[0]}; refusing to push over it" if errors else
                    f"remote head {tip[:8]} diverged from lease {lease[:8] or 'none'} and "
                    f"local {pre_head[:8]} with different content; refusing to push over it")
        _fail_closed_on_divergence(
            None, log, None, phase, evidence, disarm=False,
            kind=gitutil.SYNC_FAILED_KIND if errors else gitutil.REMOTE_DIVERGED_KIND)
    # the ownership helpers' fetch may already have moved the tracking ref to tip
    cur = gitutil.tracking_sha(branch, git.worktree, run_git=run_git, remote=remote)
    if cur != tip and not gitutil.adopt_tracking_ref(remote, branch, tip, cur,
                                                     git.worktree, run_git=run_git):
        log(f"{phase}: refs/remotes/{remote}/{branch} moved during adopt; keeping lease")
        return
    gitutil.settle_prior_heads(git.worktree, held)
    log(f"{phase}: {remote}/{branch} moved {lease[:8] or 'none'} -> {tip[:8]} "
        f"({why}); lease refreshed")


def _log_ci_wait(log, sha, bg) -> None:
    """Log the phase 7 wait for GitHub's checks. Call it right before every
    `ciwatch.watch_or_reuse` or `ciwatch.watch_live`, with no log line between:
    `bin/post-plan-fleet` reads a killed run as a plain wait only when this is the
    audit log's last line."""
    if sha and getattr(bg, "sha", None) == sha:
        log(f"phase7: reusing background CI watch for {sha[:8]}")
    else:
        log(f"phase7: watching CI for {(sha or 'unknown')[:8]} (gh pr checks --watch)…")


def _disarm_for_push(gh, pr, log) -> bool:
    """Turn auto-merge off before a push. True only when the recheck reads unarmed, or
    the adapter has no recheck."""
    gh.pr_disable_auto_merge(pr)      # disarm BEFORE the fix push
    still_armed = getattr(gh, "pr_auto_merge_armed", None)
    if still_armed is not None and still_armed(pr):
        gh.pr_disable_auto_merge(pr)  # the adapter swallows errors: retry once
        if still_armed(pr):
            # Unconfirmed: the caller keeps treating the PR as armed.
            log("phase7 armed recheck: disarm before a fix push NOT confirmed")
            return False
    log("phase7 armed recheck: disarmed before a fix push")
    return True


def _run_thread_ingestion_phase(gh, llm, git, worktree, pr, pre_posting_ids, out_dir,
                                log, res, outcome_log_path=None,
                                hold_important_declines=False, before_push=None,
                                pushed=None) -> dict:
    """Phase 4.5 wrapper: same commit/push injection as the Phase 5.5 remediation.
    Swallows everything except gate-path-edit (a local commit touched a gate-owning
    path; shipping it later would bypass the gate), push-failed (the tree and origin
    disagree; nothing downstream can reason about the head), secret-scan (the refused
    commit stays local) and remote-unreachable
    (GitHub is down; the run must reach exit 76). With `before_push` (the thread rescue)
    any other push error also becomes push-failed: auto-merge is already off and the local
    fix commit is not on the remote, so a swallowed error would read as a pushed fix.
    `pushed`, when given, counts the pushes that landed and keeps the last pushed head, so
    a later push failure can still report the threads an earlier push fixed."""
    t0 = time.monotonic()

    def _push():
        if before_push is not None and not before_push():
            raise HarnessError("push-failed", "disarm before a thread-rescue push not confirmed")
        try:
            head = _push_with_gate_fix(git, log, "phase4.5", llm=llm, worktree=worktree,
                                       out_dir=out_dir, res=res, gh=gh,
                                       pr=(pr if isinstance(git, LiveGit) else None))
            if pushed is not None:
                pushed["n"] = pushed.get("n", 0) + 1
                pushed["head"] = head or git.head()
            return head
        except HarnessError as e:
            if before_push is None or e.kind in ("push-failed", "remote-unreachable",
                                                 "secret-scan"):
                raise
            raise HarnessError("push-failed", f"thread-rescue push {e.kind}: {e.detail}") from e
        except Exception as e:
            if before_push is None:
                raise
            # auto-merge is already off; never let this read as a pushed fix
            raise HarnessError("push-failed", f"thread-rescue push {e!r}") from e

    try:
        out = run_thread_ingestion(
            gh, llm, git, worktree or ".", pr, pre_posting_ids, out_dir, log,
            outcome_log_path=outcome_log_path,
            hold_important_declines=hold_important_declines,
            include_outdated=True,   # Phase 4.5 re-runs drain outdated trusted threads left by earlier runs
            commit=lambda msg: _commit_with_gate_fix(
                git, worktree, msg, log, phase="phase4.5", llm=llm, res=res, ledger=True),
            scan=lambda pre: (secret_scan.scan_commits(worktree or ".", pre)
                              if isinstance(git, LiveGit) else ""),
            push=_push)
    except HarnessError as e:
        if e.kind in ("gate-path-edit", "push-failed", "remote-unreachable", "secret-scan"):
            raise
        log(f"phase4.5: thread ingestion failed ({e.kind}: {e.detail}); continuing, "
            "condition (11) keeps the hold")
        out = {"found": 0, "fixed": 0, "declined": 0, "skipped": 0, "last_sha": None,
               "error": public_cut.stored(f"{e.kind}: {e.detail}")}
    except Exception as e:  # noqa: BLE001 - never block the run on this step
        log(f"phase4.5: thread ingestion failed ({e!r}); continuing")
        out = {"found": 0, "fixed": 0, "declined": 0, "skipped": 0, "last_sha": None,
               "error": public_cut.stored(repr(e))}
    if outcome_log_path:
        try:
            rows = gh.review_threads_all(pr)
            if rows is not None:
                outcome_log.run_sweep(rows, pr, outcome_log_path, log, pipeline="harness")
        except Exception as e:  # noqa: BLE001 - outcome logging never affects the run
            log(f"outcome-log: sweep fetch failed ({e!r}); continuing")
    log(f"phase4.5: {out.get('found', 0)} trusted thread(s) found, {out.get('fixed', 0)} fixed, "
        f"{out.get('declined', 0)} declined, {out.get('skipped', 0)} skipped (error) "
        f"in {time.monotonic() - t0:.2f}s")
    return out


def _push_with_lease_retry(git, log, phase: str, *, pr=None, worktree=None,
                           gh_cmd=None, run_git=None) -> str:
    """Push with bounded stale-lease / stale-base retry. Returns pushed HEAD sha, or ""
    when disabled. Raises HarnessError("push-retry-cap") once the cap is spent.
    The pre-push reconcile runs only when local HEAD holds nothing the tracking ref
    lacks. With local commits ahead, the push goes out under the lease and a moved
    remote is handled by the stale-lease path below (backlog#2036).
    A stale lease on a LiveGit push also probes the branch's own remote tip after the
    re-rebase: an owned tip (tree-equivalent or patch-series-equivalent to HEAD, or
    equivalent to / an update-branch merge onto the old lease) becomes the new lease; a
    foreign or deleted tip raises remote-head-diverged without pushing.

    Two rejections get the same fetch + clean-rebase + lost-work-proof recovery: a
    stale lease (origin/<branch> moved) and a stale base (bin/pre-push-adr-hook refusing
    because origin/master moved and HEAD no longer contains it). Phase 5.5 is where the
    second one lands: the Phase 2 rebase is 20-40 minutes old by the time the
    remediation commit pushes. Any other denial re-raises unchanged."""
    if pr and worktree:
        branch = git.branch()
        expected = gitutil.tracking_sha(branch, worktree, run_git=run_git)
        local = git.head()
        if expected and not gitutil.local_has_nothing_unpushed(local, expected, worktree,
                                                               run_git=run_git):
            # Local holds commits the remote lacks. Adopting a moved remote here would
            # reset them away (backlog#2036). Push instead: the explicit lease rejects a
            # moved remote, and the stale-lease path below re-rebases the local commits
            # and adopts an owned tip (_reclaim_stale_lease) or fails closed on a foreign one.
            log(f"{phase}: local {local[:8]} is ahead of {expected[:8]}; "
                "pushing under the lease")
        elif expected:
            r = gitutil.reconcile_remote_head(pr, expected, local, branch, worktree,
                                              gh_cmd=gh_cmd, run_git=run_git,
                                              allow_stacked_child=False)  # pre-push site never adopts a stacked child
            if r.action == "diverged":
                log(f"{phase}: ERROR {r.evidence}; refusing to push over it")
                raise HarnessError(r.error_kind, f"{phase}: {r.evidence}")
            if r.action == "synced":
                log(f"{phase}: {r.evidence}; nothing to push")
                return r.remote_sha
    for attempt in range(1, _MAX_PUSH_RETRIES + 1):
        _scan_unpublished(git, phase, worktree)
        try:
            git.push()
            return git.head()
        except HarnessError as e:
            if e.kind == "push-disabled":
                log(f"{phase}: push skipped — disabled outside an approved install")
                return ""
            if is_stale_lease(e):
                why = "stale lease"
            elif is_stale_base(e):
                why = "stale base (HEAD no longer contains origin/master)"
            else:
                raise
            if attempt == _MAX_PUSH_RETRIES:
                raise HarnessError(
                    "push-retry-cap",
                    f"{phase}: {why} after {_MAX_PUSH_RETRIES} push attempts: "
                    f"{cut_output(e.detail, 300)}")
            log(f"{phase}: {why} (attempt {attempt}/{_MAX_PUSH_RETRIES}) — "
                "refetch, re-rebase, re-prove")
            snap = (_lease_snapshot(git, run_git=run_git)
                    if why == "stale lease" else None)
            _refresh_and_reprove(git, log, phase, attempt)
            if snap is not None:
                _reclaim_stale_lease(git, log, phase, snap, run_git=run_git)
    return ""  # unreachable


def _commit_with_adr_draft(git, log, phase: str, *, llm, worktree, out_dir, res) -> None:
    """One-shot ADR draft at the COMMIT site, run before commit_all() so the drafted
    ADR lands IN the Phase 2 commit. Stale-base retries are a push-time concept and
    cannot reach here at all: nothing has been pushed yet and no lease exists, which
    is the same structural guarantee _push_with_adr_draft gets from sitting outside
    _push_with_lease_retry. Exactly one draft per run (res.adr_drafted). Every drafter
    failure re-raises the ORIGINAL gate denial so the run still exits 3, never 1."""
    if not worktree:
        return
    rc, out = adr_draft.commit_gate(worktree)
    if rc == 0:
        return
    # Synthesised to carry the hook's marker, so classify_local_gate_denial() reads
    # "adr" on it exactly as it would on the real bin/pre-commit-hook denial.
    denial = HarnessError("local-gate",
                          f"{phase}: pre-commit-adr-gate: {cut_output(out.strip(), 300)}")
    if res.adr_drafted:
        log(f"{phase}: ADR denial after this run's one draft ({res.adr_path}) "
            "- failing closed")
        raise denial
    log(f"{phase}: pre-commit ADR gate denied - drafting ADR "
        f"(model={adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]})")
    plan_path = res.plan.path if (res.plan and res.plan.found) else None
    try:
        drafted = adr_draft.draft(llm, git, worktree, out_dir, log, phase=phase,
                                  plan_path=plan_path, check_mode="commit",
                                  commit=False)
    except HarnessError as e2:
        if e2.kind in (SUBPROCESS_TIMEOUT, PRECOMMIT_HANG):
            log(f"{phase}: ADR draft step timed out: {cut_output(e2.detail, 300)}")
            raise
        if e2.kind == "adr-draft-gate" and "|" in (e2.detail or ""):
            # staged, then adr-check still failed: record the path for the DM
            rel, _sha, _ = e2.detail.split("|", 2)
            res.adr_drafted, res.adr_path = True, rel
            res.adr_draft_model = adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]
        log(f"{phase}: ADR draft failed ({e2.kind}): {cut_output(e2.detail, 300)} "
            "- failing closed")
        raise denial from e2
    res.adr_drafted, res.adr_path, res.adr_draft_model = (
        True, drafted.path, drafted.model)
    log(f"{phase}: ADR drafted at {drafted.path} model={drafted.model} "
        "- staged into the pending Phase 2 commit")


def _push_with_adr_draft(git, log, phase: str, *, llm, worktree, out_dir, res,
                         pr=None) -> str:
    """One-shot ADR draft around _push_with_lease_retry. Stale-lease and stale-base
    retries happen INSIDE the inner helper; this wrapper only ever sees a denial that
    survived them, so it can never draft on a stale base and the two cannot loop.
    Exactly one draft per run (res.adr_drafted). Every drafter failure re-raises the
    ORIGINAL local-gate error so the run still exits 3 (never 1: a skill re-run would
    hit the same hook)."""
    try:
        return _push_with_lease_retry(git, log, phase, pr=pr, worktree=worktree)
    except HarnessError as e:
        if e.kind != "local-gate" or not worktree:
            raise
        if classify_local_gate_denial(e.detail or "") != "adr":
            raise
        if res.adr_drafted:
            log(f"{phase}: ADR denial after this run's one draft ({res.adr_path}) "
                "- failing closed")
            raise
        log(f"{phase}: local-gate denial classified as adr - drafting ADR "
            f"(model={adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]})")
        plan_path = res.plan.path if (res.plan and res.plan.found) else None
        pre_draft = git.head() if isinstance(git, LiveGit) else ""
        try:
            drafted = adr_draft.draft(llm, git, worktree, out_dir, log,
                                      phase=phase, plan_path=plan_path)
        except HarnessError as e2:
            if e2.kind in (SUBPROCESS_TIMEOUT, PRECOMMIT_HANG):
                log(f"{phase}: ADR draft step timed out: {cut_output(e2.detail, 300)}")
                raise
            if e2.kind == "adr-draft-gate" and "|" in (e2.detail or ""):
                # committed, then adr-check still failed: record the path for the DM
                rel, sha, _ = e2.detail.split("|", 2)
                res.adr_drafted, res.adr_path = True, rel
                res.adr_draft_model = adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]
                # The draft is committed and the outer gate fixer may still push it.
                _scan_before_push(git, phase, pre_draft, worktree)
            log(f"{phase}: ADR draft failed ({e2.kind}): {cut_output(e2.detail, 300)} "
                "- failing closed")
            raise e from e2
        res.adr_drafted, res.adr_path, res.adr_draft_model = (
            True, drafted.path, drafted.model)
        log(f"{phase}: ADR drafted at {drafted.path} model={drafted.model} "
            f"commit={drafted.sha[:12]} - re-pushing once")
        _scan_before_push(git, phase, pre_draft, worktree)
        try:
            return _push_with_lease_retry(git, log, phase, pr=pr, worktree=worktree)
        except HarnessError as e3:
            if e3.kind == "local-gate":
                log(f"{phase}: hook still denied after the ADR draft "
                    f"(class={classify_local_gate_denial(e3.detail or '')}) - "
                    f"{drafted.path} stays committed locally; failing closed")
            raise


_GATE_FIX_PUSH_SUBJECT = "chore: auto-fix local pre-push gate denial"


def _scan_before_push(git, phase: str, base: str, worktree) -> None:
    """Secret-scan base..HEAD before pushing a commit the harness wrote on its own.
    Raises HarnessError("secret-scan"), which every caller lets end the run."""
    if not isinstance(git, LiveGit):
        return
    problem = secret_scan.scan_commits(worktree or ".", base)
    if problem:
        raise HarnessError("secret-scan", f"{phase}: {problem}; the commit stays local")


_DOC_STALENESS_SUBJECT = "chore: auto-remediate doc staleness"

# Every commit subject the harness uses for agent or remediation edits. A new one goes here.
_AGENT_SUBJECT = re.compile("|".join((
    r"fix\(review\): address thread ",
    re.escape(_GATE_FIX_PUSH_SUBJECT),
    r"docs: add ADR-\S+ .*\(drafted by the post-plan harness\)",
    re.escape(cifix.CI_FIX_COMMIT_MSG).replace(re.escape("{n}"), r"\d+"),
    re.escape(conformance_fix.COMMIT_MSG),
    re.escape(metafix.META_FIX_COMMIT_MSG),
    re.escape(prosefix.PROSE_FIX_COMMIT_MSG),
    re.escape(_DOC_STALENESS_SUBJECT),
)))


def _scan_unpublished(git, phase: str, worktree) -> None:
    """Secret-scan every commit this push would publish. A refused commit stays on the local
    branch, so this check, which every push goes through, is what stops the next run from
    pushing it. Raises HarnessError("secret-scan")."""
    if not isinstance(git, LiveGit) or not git.push_remote:
        return
    problem = secret_scan.scan_unpublished(worktree or git.worktree, git.branch(),
                                           remote=git.push_remote,
                                           agent_subject=_AGENT_SUBJECT)
    if problem:
        raise HarnessError("secret-scan",
                           f"{phase}: {problem}; nothing was pushed. Take it out of every "
                           "unpushed commit on this branch, then re-run")


def _publish_gate_fix(gh, pr, res, log) -> None:
    """Upsert the gate-fix block into the live PR body. Never raises: the fix and the
    push already succeeded, and the record is still in result.json and audit.log."""
    try:
        block = render_gate_fix(res.gate_fix)
        if not block:
            return
        gh.pr_edit_body(pr, upsert_gate_fix(gh.pr_body_fresh() or "", block))
        log(f"gatefix: recorded in PR #{pr} body")
    except Exception as exc:  # noqa: BLE001 - the record is best-effort here
        log(f"gatefix: PR body record failed: {exc}")


def _push_with_gate_fix(git, log, phase, *, llm, worktree, out_dir, res, pr=None,
                        gh=None) -> str:
    """Push-site gate fixer, outermost: the ADR wrapper acts first on its own class;
    any denial that survives it gets one fixer, one fix commit, one re-push."""
    try:
        return _push_with_adr_draft(git, log, phase, llm=llm, worktree=worktree,
                                    out_dir=out_dir, res=res, pr=pr)
    except HarnessError as e:
        if e.kind == PLAN_ROWS_KIND:
            log(f"{phase}: push refused, plan rows NOT-APPLIED; gatefix skipped")
            raise
        if e.kind == "local-gate" and worktree and git.is_dirty():
            log(f"{phase}: gatefix skipped: dirty tree at push site")
            raise
        outcome = _attempt_gate_fix(e, llm=llm, worktree=worktree, res=res, log=log,
                                    phase=phase)
        if outcome is None:
            raise
        if outcome.status != "fixed":
            res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="not-run")
            log(f"{phase}: gate fixer {outcome.status} - failing closed")
            raise
        try:
            pre_fix = git.head() if isinstance(git, LiveGit) else ""
            fix_commit = git.commit_all(f"{_GATE_FIX_PUSH_SUBJECT}\n\n{_GATE_FIX_NOTE}")
            _scan_before_push(git, phase, pre_fix, worktree)
            pushed = _push_with_lease_retry(git, log, phase, pr=pr, worktree=worktree)
        except HarnessError as e2:
            res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="denied")
            if e2.kind == "local-gate":
                log(f"{phase}: {e2.cmd or 'git'} still denied after the gate fix "
                    f"(class={classify_local_gate_denial(e2.detail or '')}); the fix "
                    "stays local - failing closed")
                raise e from None
            raise
        res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="passed")
        log(f"{phase}: gate fix committed {fix_commit[:12]} and re-push passed")
        if gh is not None and pr:
            _publish_gate_fix(gh, pr, res, log)
        return pushed


class StackedChildAdopted(Exception):
    """A merged stacked child PR moved the remote head after the review pass. Deliberately
    outside the HarnessError tree, so no inner `except HarnessError` can swallow it.
    run()'s outer handler ends it. The red-CI rescue notes it and raises it again."""

    def __init__(self, phase, remote_sha, child_prs, evidence, prior_sha):
        super().__init__(evidence)
        self.phase, self.remote_sha, self.child_prs = phase, remote_sha, tuple(child_prs)
        self.prior_sha = prior_sha  # sha the call site passed; ciwatch may have followed a rebase since, so gitutil.prior_heads wins


def _restart_for_stacked_child(gh, log, pr, phase, r, *, prior_sha, bg_ci=None):
    """Disarm, stop the old-tree CI watch, drop the old-tree review marker, then raise."""
    if pr:
        gh.pr_disable_auto_merge(pr)  # stacked child: disarm before restart
    if bg_ci is not None:
        ciwatch.reap_background_watch(bg_ci)  # stacked child: stop the old-tree CI watch
    if pr:
        try:  # an old-tree slim review must not read as a review of the new tree
            os.remove(_slim_done_marker_path(pr))
        except OSError:
            pass
    prs = ", ".join(f"#{n}" for n in r.child_prs)
    log(f"{phase}: stacked child PR(s) {prs} merged into this branch; auto-merge "
        f"disarmed; restarting review, CI and arming on {r.remote_sha[:8]}")
    raise StackedChildAdopted(phase, r.remote_sha, r.child_prs, r.evidence, prior_sha)


def _reconcile_or_restart(git, gh, log, pr, sha, worktree, phase, *, stacked_restarts,
                          bg_ci=None, gh_cmd=None, run_git=None):
    """reconcile_remote_head for a post-review site. The stacked-child case is
    allowed only on the first pass; on the restart pass it comes back diverged."""
    r = gitutil.reconcile_remote_head(pr, sha, git.head(), git.branch(), worktree,
                                      gh_cmd=gh_cmd, run_git=run_git,
                                      allow_stacked_child=(stacked_restarts == 0))
    if r.action == "stacked-child":
        _restart_for_stacked_child(gh, log, pr, phase, r, prior_sha=sha, bg_ci=bg_ci)
    return r


def _record_stacked_child(res, sc) -> None:
    """Pass-1 result after a stacked child adoption. FAILED, so any caller that
    does not re-run fails closed."""
    res.terminal = TerminalState.FAILED
    res.error_kind = "stacked-child-restart"
    res.error = f"stacked-child-restart: {sc}"
    res.stacked_child_restart = (", ".join(f"#{n}" for n in sc.child_prs)
                                 + f" merged into this branch at {sc.remote_sha[:8]} ({sc.phase})")


def _fail_closed_on_phase2_watch(log, bg_ci, sha: str) -> None:
    """The watch started on the pushed head came back "diverged"."""
    if bg_ci.error_kind != gitutil.REMOTE_DIVERGED_KIND:
        log(f"phase2: ERROR {bg_ci.evidence}; failing closed")
    else:
        log(f"phase2: ERROR remote head {bg_ci.remote_sha[:8]} diverged from "
            f"pushed {sha[:8]} with different content; failing closed")
    raise HarnessError(bg_ci.error_kind, f"phase2: {bg_ci.evidence}")


def _fail_closed_on_divergence(gh, log, pr, phase: str, evidence: str, *,
                               disarm: bool, deleted_lease: str = "",
                               kind: str = gitutil.REMOTE_DIVERGED_KIND) -> None:
    """Remote PR head was rewritten with different content, or the sync to it was
    refused or failed (`kind` = UNCOMMITTED_KIND / SYNC_FAILED_KIND), or a comparison with
    it could not run (SYNC_FAILED_KIND), or it landed on a
    commit nobody checked (UNCHECKED_HEAD_KIND). Never push over it.
    `deleted_lease`: the branch is gone from the remote; the full lease SHA rides on
    the error so `_already_shipped` can check whether GitHub merged exactly it."""
    if disarm and pr:
        gh.pr_disable_auto_merge(pr)
    log(f"{phase}: ERROR {evidence}; failing closed ({kind})")
    err = HarnessError(kind, f"{phase}: {evidence}")
    err.deleted_lease = deleted_lease
    raise err


def _reconcile_before_arm(git, log, gh, worktree, pr, sha, bg_ci, out_dir, *,
                          gh_cmd=None, run_git=None, stacked_restarts=0):
    """Pre-arm remote-head check. Returns (sha, bg_ci); raises on divergence."""
    r = _reconcile_or_restart(git, gh, log, pr, sha, worktree, "phase6.5",
                              stacked_restarts=stacked_restarts, bg_ci=bg_ci,
                              gh_cmd=gh_cmd, run_git=run_git)  # pre-arm site
    if r.action == "diverged":
        ciwatch.reap_background_watch(bg_ci)
        # A refused or failed sync can hide a merged stacked child on an armed PR.
        # Adopting that child disarms (_restart_for_stacked_child), so this does too.
        _fail_closed_on_divergence(gh, log, pr, "phase6.5", r.evidence,
                                   disarm=r.error_kind in (gitutil.UNCOMMITTED_KIND,
                                                           gitutil.SYNC_FAILED_KIND),
                                   kind=r.error_kind)
    if r.action == "synced":
        log(f"phase6.5: {r.evidence}; CI watch restarted on {r.remote_sha[:8]}")
        ciwatch.reap_background_watch(bg_ci)
        bg_ci = ciwatch.start_background_watch(worktree, pr, r.remote_sha, out_dir)
        return r.remote_sha, bg_ci
    return sha, bg_ci


def _resolve_behind(git, gh, log, res, worktree, pr, sha, outcome, out_dir,
                    *, run_started=None, stacked_restarts=0):
    """Bounded BEHIND resolution. Returns (sha, outcome). When the cap is spent
    and the branch is still BEHIND, auto-merge stays armed and the PR is handed
    to .github/workflows/update-behind-prs.yml (ADR-0081); retry_cap is never
    set here. Divergence inside the loop still disarms (see the disarm=True
    call sites below). When run_started is given, a pass is skipped once the
    remaining _CI_FIX_WALL_BUDGET_SECS budget is below
    max(_BEHIND_CI_EXPECTED_SECS, the longest pass measured so far); auto-merge
    stays armed and the same update-behind-prs.yml hand-off applies."""
    strict = gh.branch_protection_strict()
    longest_pass = 0.0
    for attempt in range(1, _MAX_BEHIND_RETRIES + 1):
        mss = gh.merge_state_status(pr)
        if mss != "BEHIND":
            return sha, outcome
        if not strict:
            log("phase7: BEHIND but required checks are not strict — "
                "leaving auto-merge armed")
            return sha, outcome
        if run_started is not None:
            remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
            need = max(_BEHIND_CI_EXPECTED_SECS, longest_pass)
            if remaining < need:
                log(f"phase7: BEHIND re-rebase {attempt}/{_MAX_BEHIND_RETRIES} "
                    f"skipped: wall budget {int(remaining)}s left < {int(need)}s "
                    "expected CI pass; leaving auto-merge armed; "
                    ".github/workflows/update-behind-prs.yml (ADR-0081) "
                    "carries the PR to merge")
                return sha, outcome
        pass_started = time.time()
        log(f"phase7: BEHIND (re-rebase {attempt}/{_MAX_BEHIND_RETRIES})")
        if worktree and os.path.isdir(worktree):
            r = _reconcile_or_restart(git, gh, log, pr, sha, worktree, "phase7", stacked_restarts=stacked_restarts)  # BEHIND loop
            if r.action == "diverged":
                _fail_closed_on_divergence(gh, log, pr, "phase7", r.evidence, disarm=True,
                                           kind=r.error_kind)
            if r.action == "synced":
                log(f"phase7: {r.evidence}")
                sha = r.remote_sha
        _refresh_and_reprove(git, log, "phase7", attempt)
        sha = _push_with_lease_retry(git, log, "phase7", pr=pr,
                                     worktree=worktree) or git.head()
        _live_wt = bool(worktree and os.path.isdir(worktree))
        bg = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                            **({'verify_head': True} if _live_wt else {}))
        _log_ci_wait(log, sha, bg)
        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                         **({'verify_head': True, 'allow_stacked_child': stacked_restarts == 0} if _live_wt else {}))
        if outcome.stacked_child is not None:
            _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, prior_sha=sha, bg_ci=bg)
        if outcome.diverged:
            ciwatch.reap_background_watch(bg)
            _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence,
                                       disarm=True, kind=outcome.error_kind)
        if outcome.head_sha:
            sha = outcome.head_sha
        ciwatch.reap_background_watch(bg)
        longest_pass = max(longest_pass, time.time() - pass_started)
        log(f"phase7 ci(re-rebase {attempt}): exit={outcome.exit_code} "
            f"failed={outcome.failed}")
        if outcome.exit_code != 0:
            return sha, outcome
    if gh.merge_state_status(pr) == "BEHIND":
        log(f"phase7: BEHIND cap hit after {_MAX_BEHIND_RETRIES} re-rebases — "
            "leaving auto-merge armed; .github/workflows/update-behind-prs.yml "
            "(ADR-0081) carries the PR to merge")
    return sha, outcome


# bin/automouse/run caps the whole post-plan at MAX_PP_SECS=5400. Leave 600s for
# Phase 9/10 and teardown; test_ci_fix_budget_below_max_pp_secs pins the relation.
_CI_FIX_WALL_BUDGET_SECS = 4800
_CI_FIX_MIN_ITER_SECS = 1200   # one Opus fix plus one CI cycle; less than this, stop
_CI_FIX_REWATCH_FLOOR_SECS = 300   # less than this after a push: record the head, skip the watch
_STALE_RED_FAST_WATCH_SECS = 30   # a recorded watch shorter than this saw an already-settled red
_STALE_RED_GRACE_SECS = 90        # wait before re-reading checks; a superseding run registers in seconds
_LOG_WAIT_SECS = _CI_FIX_REWATCH_FLOOR_SECS   # per attempt: total refetch wait for an in-progress log
_LOG_POLL_SECS = 30                            # refetch interval; matches watch_live's settle_wait


def _phase7_stop(log, trail: list[str], attempt: int, sha, stage: str,
                 e: HarnessError, local_sha=None) -> str:
    """Log and record a Phase 7 attempt that stopped on an error. `stage` is
    "llm", "commit" or "push". `local_sha` is the local ci-fix commit, named in
    the unpushed-commit line. Returns the `last` outcome token."""
    last = f"error:{e.kind}"
    tail = " | ".join(_error_tail(e.full_output or e.detail))
    log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
        f"outcome={last} stage={stage} sha={str(sha)[:8]}")
    log(f"phase7 ci-fix {stage}-time denial: {tail or '(no output captured)'}")
    trail.append(f"attempt {attempt}: {last} ({stage}-time): {tail or 'no output captured'}")
    if stage == "commit":
        log("ci-fix: no commit was made; the edits are uncommitted in the worktree")
    elif stage == "push":
        log("ci-fix commit is LOCAL and unpushed; "
            "the next bin/post-plan-now run ships it"
            + (f" ({str(local_sha)[:12]})" if local_sha else ""))
    return last


_PR_MERGED_MID_FIX = "pr-merged-mid-fix"


def _pr_merged_now(gh, pr, log, where: str) -> dict | None:
    """{"number", "url"} when this run's own PR is MERGED right now, else None.
    A probe error, a missing probe, or a merged PR with another number is unknown,
    and unknown is never merged: the caller keeps today's ci-fix flow."""
    try:
        merged = gh.merged_pr()
    except Exception as exc:  # noqa: BLE001 - unknown means keep current behavior
        log(f"phase7 ci-fix: merged probe {where} attempt failed ({exc!r}); continuing")
        return None
    try:
        same = bool(merged) and int(merged.get("number") or 0) == int(pr)
    except (TypeError, ValueError, AttributeError):
        same = False
    if not same:
        return None  # unknown: never merged
    return {"number": int(pr), "url": merged.get("url") or ""}


def _raise_merged_mid_fix(log, merged: dict, attempt: int, where: str, note: str):
    """End Phase 7 as already-shipped: GitHub merged this PR, so a fix is moot."""
    log(f"phase7 ci-fix: PR #{merged['number']} merged {where} attempt {attempt}; {note}")
    err = HarnessError(_PR_MERGED_MID_FIX,
                       f"PR #{merged['number']} merged {where} ci-fix attempt {attempt}")
    err.merged = {**merged, "why": f"PR merged {where} phase7 ci-fix attempt {attempt}"}
    raise err


def _stale_red_wait(secs: float) -> None:
    """The stale-red grace wait; a seam so tests never sleep."""
    time.sleep(secs)


def _read_log(path: str) -> str:
    try:
        with open(path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _split_finished_log(dest, full_dest):
    """Keep a finished --log-failed body byte-exact at full_dest and leave dest holding
    only its failed step. The full copy is written first and the trimmed text swaps in
    through a temp file, so on any write failure full_dest is removed and dest still
    holds the full log (the prompt then names no fallback). An empty body is left alone."""
    finished_raw = _read_log(dest)
    if not finished_raw.strip():
        return
    trimmed_tmp = dest + ".tmp"
    try:
        shutil.copyfile(dest, full_dest)
        with open(trimmed_tmp, "w", encoding="utf-8") as fh:
            fh.write(cifix.trim_job_log(finished_raw, label=cifix.FINISHED_LOG_LABEL))
        os.replace(trimmed_tmp, dest)
    except OSError:
        for path in (trimmed_tmp, full_dest):
            try:
                os.unlink(path)
            except OSError:
                pass


def _fetch_failed_log(gh, log, run_id, job_id, dest, *, wait_left, run_started,
                      full_dest=None):
    """Fetch one failed job's log into dest. gh refuses while the run ("run N") or
    the job ("job N") is still in progress. A run refusal reads the finished job
    through the jobs API at once; otherwise refetch every _LOG_POLL_SECS until
    wait_left runs out or the ci-fix budget could no longer fund an attempt.
    Returns (ok, wait_left). On a give-up dest is removed, so nothing downstream
    reads a refusal as a log. With full_dest, a finished log keeps its full text at
    full_dest and dest holds only the failed step; the jobs-API branch never writes
    full_dest."""
    if full_dest is not None:
        try:
            os.unlink(full_dest)
        except OSError:
            pass
    while True:
        gh.run_log_failed(run_id, job_id, dest)
        kind = cifix.log_in_progress(_read_log(dest))
        if kind is None:
            if full_dest:
                _split_finished_log(dest, full_dest)
            return True, wait_left
        if kind == "run" and gh.job_log(job_id, dest):
            raw = _read_log(dest)
            if cifix.log_in_progress(raw) is None:
                try:
                    with open(dest, "w") as fh:
                        fh.write(cifix.trim_job_log(raw))
                except OSError:
                    pass
                log(f"phase7 ci-fix: job {job_id} log read through the jobs API "
                    f"(run {run_id} still in progress)")
                return True, wait_left
        remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
        if wait_left < _LOG_POLL_SECS or remaining - _LOG_POLL_SECS < _CI_FIX_MIN_ITER_SECS:
            log(f"phase7 ci-fix: {kind} log for job {job_id} still in progress; giving up")
            try:
                os.unlink(dest)
            except OSError:
                pass
            return False, wait_left
        log(f"phase7 ci-fix: {kind} {run_id if kind == 'run' else job_id} still in progress; "
            f"refetching its log in {_LOG_POLL_SECS}s")
        wait_left -= _LOG_POLL_SECS
        _stale_red_wait(_LOG_POLL_SECS)


def _stale_red_regrace(log, worktree, pr, sha, outcome, out_dir, run_started):
    """Re-read checks once when the red came from a recorded watch. A watch that
    finished within seconds saw a settled red that a new run may already have
    superseded, so it waits out the grace first. A slower watch acts only when a newer
    run is pending. Returns the outcome to act on; any unknown keeps the original red."""
    took = ciwatch.watch_duration(out_dir, sha)
    if took is None:  # unknown keeps the red
        return outcome
    fast = took < _STALE_RED_FAST_WATCH_SECS
    wait = _STALE_RED_GRACE_SECS if fast else 0
    remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
    if remaining - wait < _CI_FIX_MIN_ITER_SECS:
        log(f"phase7 ci-fix: stale-red re-probe skipped ({int(remaining)}s budget left)")
        return outcome
    if fast:
        log(f"phase7 ci-fix: recorded watch took {took:.0f}s; re-probing checks in "
            f"{_STALE_RED_GRACE_SECS}s before spending a fix attempt")
        _stale_red_wait(_STALE_RED_GRACE_SECS)
    rows = ciwatch.snapshot_checks(worktree, pr)
    if not fast and ciwatch.regrace_verdict(rows) != "pending":
        log(f"phase7 ci-fix: recorded watch took {took}s; no newer run pending, keeping the red")
        return outcome
    return _regrace_act(log, worktree, pr, sha, outcome, rows, run_started, "stale-red")


def _regrace_act(log, worktree, pr, sha, outcome, rows, run_started, tag):
    verdict = ciwatch.regrace_verdict(rows)
    log(f"phase7 ci-fix {tag} re-probe: verdict={verdict} sha={str(sha)[:8]}")
    if verdict == "green":  # live green read
        return ciwatch.CiOutcome(0, [], outcome.evidence + f" ({tag.replace('-', ' ')}: re-probe green)")
    if verdict == "pending":
        remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
        _log_ci_wait(log, sha, None)
        fresh = ciwatch.watch_live(worktree, pr, timeout=max(300, int(remaining - 120)))
        log(f"phase7 ci-fix {tag} re-watch: exit={fresh.exit_code} failed={fresh.failed}")
        return fresh if fresh.exit_code in (0, 8) else outcome
    if verdict == "red":
        failed = sorted({str(r.get("name")) for r in rows if r.get("name")
                         and str(r.get("bucket") or "").lower() in ("fail", "cancel")})
        return ciwatch.CiOutcome(8, failed or list(outcome.failed),
                                 outcome.evidence + f" ({tag} re-probe: still red)")
    return outcome


def _rederive_unsettled(log, worktree, pr, sha, outcome, names, run_started):
    """A failed check restarted or reran after the red was read: wait out the grace,
    then act on a fresh snapshot exactly as the stale-red re-probe does."""
    remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
    if remaining - _STALE_RED_GRACE_SECS < _CI_FIX_MIN_ITER_SECS:
        log(f"phase7 ci-fix: restarted-check re-read skipped ({int(remaining)}s budget left)")
        return outcome
    log(f"phase7 ci-fix: {', '.join(names)} restarted or rerunning; "
        f"re-reading checks in {_STALE_RED_GRACE_SECS}s")
    _stale_red_wait(_STALE_RED_GRACE_SECS)
    return _regrace_act(log, worktree, pr, sha, outcome,
                        ciwatch.snapshot_checks(worktree, pr), run_started, "restarted-check")


def _phase7_rewatch(gh, log, res, worktree, pr, sha, out_dir, run_started,
                    stacked_restarts=0):
    """Re-watch CI on a freshly pushed Phase 7 head. Returns (outcome, sha). Too little
    budget left skips the watch and hands back an indeterminate outcome."""
    remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
    if remaining - 120 < _CI_FIX_REWATCH_FLOOR_SECS:
        log(f"phase7 ci-fix: wall-clock budget exhausted after dep catch-up "
            f"({int(remaining)}s left); CI on {str(sha)[:8]} not re-watched")
        return ciwatch.CiOutcome(-1, [], "budget exhausted after dep catch-up"), sha
    bg = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                        timeout=int(remaining - 120), verify_head=True)
    try:
        _log_ci_wait(log, sha, bg)
        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                         timeout=int(remaining - 120), verify_head=True,
                                         allow_stacked_child=(stacked_restarts == 0))
    finally:
        ciwatch.reap_background_watch(bg)
    if outcome.stacked_child is not None:
        _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, prior_sha=sha)
    if outcome.diverged:
        _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence,
                                   disarm=True, kind=outcome.error_kind)
    if outcome.head_sha and outcome.head_sha != sha:
        sha = outcome.head_sha
        res.ci_head = sha
    return outcome, sha


def _meta_check_skip(gh, pr, res, names, out_dir, *, log, run_started) -> "list[str] | None":
    """Phase-2 check names that explain a Meta-checks-only red, or [] to run ci-fix
    as today. Every fetch or read failure fails open to [].
    None means the Meta-checks log stayed in progress after the refetch wait; the caller skips the attempt."""
    if not cifix.meta_only(names):
        return []
    recorded = [f.get("name") for f in (res.meta_check_failures or [])]
    if not recorded:
        return []
    skip_dir = os.path.join(out_dir, "ci-fix-meta-skip")
    dest = os.path.join(skip_dir, "Meta-checks.log")
    try:
        checks = gh.pr_checks_json(pr)
        if cifix.unsettled_refs(checks, [cifix.META_CHECK_NAME]):
            return []  # restarted or rerunning: the loop's state gate re-reads CI
        ref = cifix.failed_job_refs(checks, [cifix.META_CHECK_NAME]).get(cifix.META_CHECK_NAME)
        if not ref:
            return []
        os.makedirs(skip_dir, exist_ok=True)
        try:
            os.unlink(dest)  # never judge a stale log from an earlier iteration
        except FileNotFoundError:
            pass
        ok, _ = _fetch_failed_log(gh, log, *ref, dest, wait_left=_LOG_WAIT_SECS, run_started=run_started)
        if not ok:
            return None
        with open(dest, encoding="utf-8", errors="replace") as fh:
            text = fh.read()
    except (HarnessError, OSError, subprocess.SubprocessError):
        return []
    return cifix.attribute_meta_failure(text, recorded)


def _cifix_reanchor_report(res, worktree) -> str:
    """The plan's NOT-APPLIED rows as `plan-exec-mutations match` reports them, or ""."""
    plan = getattr(res, "plan", None)
    if not (plan and getattr(plan, "found", False) and getattr(plan, "path", None)):
        return ""
    return plan_reanchor.not_applied_rows(plan.path, worktree)[1]


def _cifix_plan_rows_refused(err, log) -> bool:
    """True when the pre-push hook refused a ci-fix push for NOT-APPLIED plan rows. The
    commit stays local and the next attempt's re-anchor set holds the rows it broke."""
    if err.kind == PLAN_ROWS_KIND:
        log("phase7 ci-fix: push refused, plan rows NOT-APPLIED; next iteration re-anchors")
        return True
    return False


def _ci_fix_plan_text(res, fixture) -> str:
    """Plan text for the own-gate skip's Plan checks test, or "" on any doubt."""
    if fixture and fixture.get("plan_content"):
        return fixture["plan_content"]
    plan = getattr(res, "plan", None)
    if not (plan and plan.found and plan.path):
        return ""
    try:
        with open(plan.path, encoding="utf-8", errors="replace") as fh:
            return fh.read()
    except OSError:
        return ""


def _own_gate_skip(git, res, names, out_dir, *, worktree, plan_text, diff_base,
                   log=None) -> list[str]:
    """bin/check-* files this PR changes that phase 2's record blames for the red, or
    [] to run ci-fix as today. Fetches no CI log (backlog#2068). Every read failure
    fails open to []."""
    if cifix.META_CHECK_NAME not in names:
        return []
    recorded = [f.get("name") for f in (getattr(res, "meta_check_failures", None) or [])]
    if not recorded:
        return []  # nothing to attribute, so read no git state
    if cifix.meta_only(names):
        try:
            with open(os.path.join(out_dir, "ci-fix-meta-skip", "Meta-checks.log"),
                      encoding="utf-8", errors="replace") as fh:
                if cifix.meta_log_steps(fh.read()):
                    return []  # a parseable log already gave _meta_check_skip's verdict
        except OSError:
            pass
    try:
        changed = git.changed_files(diff_base or "origin/master")
    except (HarnessError, OSError, subprocess.SubprocessError):
        return []
    present = [p for p in changed if p.startswith(cifix.OWN_GATE_PREFIX)
               and os.path.isfile(os.path.join(worktree or ".", p))]
    return cifix.own_gate_attribution(names, recorded, present, plan_text, log=log)


def _post_ci_survivor(gh, pr, survivors, trail, probed, refused, log, *, replies=()):
    """Post the ci-fix survivor comment; a post failure is logged, never raised."""
    try:
        gh.post_review_summary(
            pr, cifix.SURVIVOR_TITLE,
            cifix.survivor_comment(
                survivors, trail, probed,
                refused=[(a, r, cifix_ship.quote_proposal(t, _redact)) for a, r, t in refused],
                replies=list(replies)))
    except (HarnessError, OSError, subprocess.SubprocessError):
        log("phase7 ci-fix: survivor comment not posted")


def _keep_reply(replies, attempt, result, reply) -> None:
    """Queue a no-fix attempt's reply for the survivor comment, redacted and fenced."""
    if isinstance(reply, str) and reply.strip():
        replies.append((attempt, result, cifix_ship.quote_proposal(
            reply, _redact, limit=cifix.FIXER_REPLY_LIMIT)))


def _live_review_owed(gh, pr, worktree, master_sha, sticky, current_tree, out_dir, log) -> dict:
    """The review-owed record for a live run. A head with no review yet is left for
    bin/review-late-push-starter, which waits for green CI. That job never starts a held
    PR, so a degraded review of this head is retried here."""
    rd = review_done.gate_state(gh, pr, log)
    if rd["state"] == "hold" and review_done.DEGRADED_REASON in rd["why"]:
        return fidelity.fire_review_owed(worktree, master_sha, pr, sticky, current_tree,
                                         out_dir, live=True, log=log)
    verdict = {"wait": "REVIEW-OWED", "pass": "REVIEW-CURRENT", "hold": "REVIEW-HELD"}[rd["state"]]
    why = rd["why"] + ("; it starts once CI is green" if rd["state"] == "wait" else "")
    return {"verdict": verdict, "reason": why, "fired": False, "command": ""}


def _plan_guard_key(git, plan) -> str:
    """Plan bytes plus the PR's changed lines. A harness update or a rebase leaves it alone.
    A human plan edit or a new change to the PR moves it. "" when the plan or the diff
    cannot be read."""
    path = getattr(plan, "path", None)
    plan_hash = "no-plan"
    if path:
        try:
            with open(path, "rb") as fh:
                plan_hash = hashlib.sha256(fh.read()).hexdigest()
        except OSError:
            return ""
    try:
        changes = plan_guard.change_id(git.diff_vs_base())
    except Exception:  # noqa: BLE001 - an unknown key keeps a recorded hold
        return ""
    return f"{plan_guard.KEY_PREFIX}{plan_hash}:{changes}" if changes else ""


def _plan_guard_sync(llm, git, plan, log, *, out_dir, live, state_dir, slug,
                     opening=False) -> tuple:
    """This run's plan-guard reasons plus a prior run's for the same plan and PR diff.
    Records them so the next run holds too. The opening sync records no key: this run's own
    commits move the key, so a kill before the next sync would otherwise release the hold."""
    ran = plan_guard.hold_reasons(llm)
    if not (live or state_dir is not None):
        return ran
    record_dir = _state_dir(out_dir, live, state_dir)
    if not ran and not plan_guard.has_record(record_dir, slug):
        # Nothing held and nothing recorded: skip the patch-id read entirely.
        plan_guard.standing(llm, lambda: ())
        return ran
    key = _plan_guard_key(git, plan)
    prior = plan_guard.standing(llm, lambda: plan_guard.persisted_reasons(record_dir, slug, key))
    reasons = ran + tuple(r for r in prior if r not in ran)
    if reasons and (key or ran) and not plan_guard.persist(
            record_dir, slug, "" if opening else key, reasons):
        log("plan-guard: hold record NOT written; the next run may not hold")
    return reasons


def _plan_guard_hold_now(gh, pr, log) -> None:
    """Disarm and mark the sticky held as soon as a ci-fix hold exists. /pr-review's
    settle step runs in another process and reads only the sticky, so without this it can
    arm the PR while ci-fix is still pushing and watching CI."""
    held = plan_guard.arm_blockers(gh)
    if held:
        _decline_arm_relayed(gh, pr, log, "; ".join(held))


def _plan_guard_hold_on_exit(llm, git, gh, res, plan, log, **guard_kw) -> None:
    """A HarnessError or UsagePause can leave the run before any sync or arm check.
    Record this run's hold, and on a FAILED run disarm and mark the PR. A hold carried from
    a prior run gets its key back here (the opening sync cleared it). Never raises."""
    held = plan_guard.hold_reasons(llm)
    if not held and not plan_guard.carried(llm):
        return
    try:
        _plan_guard_sync(llm, git, plan, log, **guard_kw)
        if held and res.terminal == TerminalState.FAILED:
            pr = res.pr_number or gh.pr_number()
            if pr:
                _plan_guard_hold_now(gh, pr, log)
    except Exception as exc:  # noqa: BLE001 - must not mask the run's own exit
        log(f"plan-guard: hold on exit failed ({type(exc).__name__}: {exc})")


def _with_plan_guard_holds(inputs, reasons):
    """Arming inputs with the plan-guard reasons added to the Plan checks holds."""
    if not reasons:
        return inputs
    return dataclasses.replace(inputs, plan_checks_holding=plan_guard.merge_holds(
        inputs.plan_checks_holding, reasons))


def _ci_fix_loop(git, gh, llm, log, res, *, worktree, pr, sha, outcome, out_dir,
                 mode, fixture, run_started, md_state_dir=None, slug="",
                 stacked_restarts=0, diff_base=None, before_push=None):
    """Phase 7 CI fix loop — attempts to fix red CI with Opus.

    Returns (sha, outcome) where outcome reflects the post-fix CI state.
    `before_push` runs just before each push (backlog#2069).
    """
    # 1. Entry guards
    if outcome.exit_code != 8:
        return sha, outcome
    if not outcome.failed:
        log("phase7 ci-fix: exit 8 with no failed-check names - nothing to target")
        return sha, outcome

    # 2. Signoff-only check
    kind, names = cifix.triage(outcome.failed)
    if kind == "green":
        log("phase7 ci-fix: only human-signoff failed - treating CI as green")
        return sha, ciwatch.CiOutcome(0, [], outcome.evidence + " (human-signoff dropped)")

    replies: list[tuple[int, str, str]] = []  # (attempt, outcome, quoted fixer reply)
    # 3. Dirty tree guard
    if git.is_dirty():
        log("phase7 ci-fix: skipped - dirty worktree")
        survivors = cifix.triage(outcome.failed)[1]
        try:
            gh.post_review_summary(pr, cifix.SURVIVOR_TITLE,
                                   cifix.survivor_comment(survivors or outcome.failed,
                                                          [], False))
        except (HarnessError, OSError, subprocess.SubprocessError):
            log("phase7 ci-fix: survivor comment not posted")
        return sha, outcome

    # 3b. Stale-red guard: a red from a seconds-long watch may already be superseded.
    if mode != "replay":
        outcome = _stale_red_regrace(log, worktree, pr, sha, outcome, out_dir, run_started)

    # 4. Replay rewatch queue
    queue = list((fixture or {}).get("ci_fix_rewatch") or []) if mode == "replay" else []

    # 5. Loop state
    attempt = 0
    probed = False
    last = None
    trail: list[str] = []
    dep_caught_up = False
    refused: list[tuple[int, str, str]] = []
    rederived_for = -1  # attempt slot whose restarted checks were already re-read
    # (sha, reds, attempt) that a no-change attempt left red
    given_up: tuple[str, set[str], int] | None = None
    rerun_names: set[str] = set()  # checks whose failed job the probe really restarted

    while True:
        kind, names = cifix.triage(outcome.failed)

        # Indeterminate or green — done; check exit_code first so a timeout with
        # failed==[] is never washed green by the triage path below.
        if outcome.exit_code != 8:
            return sha, outcome
        if kind == "green":
            log("phase7 ci-fix: only human-signoff failed - treating CI as green")
            return sha, ciwatch.CiOutcome(0, [], outcome.evidence + " (human-signoff dropped)")

        # Meta-checks skip: phase 2 already recorded this failure locally and ci-fix
        # cannot edit gate-owned files, so spend no LLM attempt and no rerun probe.
        # Fails open on any doubt. `outcome` is returned unchanged, so CI stays red
        # and no arming path can fire on it.
        if kind == "actionable":
            skipped = _meta_check_skip(gh, pr, res, names, out_dir, log=log, run_started=run_started)
            if skipped:
                trail.append(cifix.meta_skip_note(skipped))
                log(f"phase7 ci-fix: skipped - {cifix.META_CHECK_NAME} red on "
                    f"{', '.join(skipped)} (phase 2 recorded it locally); "
                    f"{attempt} LLM attempt(s) spent")
                _post_ci_survivor(gh, pr, names, trail, probed, refused, log, replies=replies)
                return sha, outcome
            # Own-gate skip (backlog#2010): phase 2 recorded a failing gate that this PR's
            # own diff changes, so ci-fix cannot fix it. Runs after the log-based skip
            # declined or its log stayed in progress (it reads no CI log), and returns
            # `outcome` unchanged (CI stays red).
            own_gates = _own_gate_skip(git, res, names, out_dir, worktree=worktree,
                                       plan_text=_ci_fix_plan_text(res, fixture),
                                       diff_base=diff_base, log=log)
            if skipped is None and not own_gates:
                note = (f"ci-fix skipped - Meta checks log still in progress after "
                        f"{_LOG_WAIT_SECS}s; {attempt} LLM attempt(s) spent")
                log(f"phase7 {note}")
                trail.append(note)
                break
            # A restarted or rerunning check makes `names` stale: drop the skip so the
            # restarted-check gate below re-reads CI.
            if own_gates and mode != "replay" and cifix.unsettled_refs(
                    gh.pr_checks_json(pr), names):
                own_gates = []
            if own_gates:
                recorded =[f.get("name") for f in (res.meta_check_failures or [])]
                trail.append(cifix.own_gate_skip_note(own_gates, recorded))
                log(f"phase7 ci-fix: skipped - {cifix.META_CHECK_NAME} red on gate "
                    f"{', '.join(own_gates)}, a file this PR changes (phase 2 recorded "
                    f"{', '.join(recorded)}); {attempt} LLM attempt(s) spent")
                _post_ci_survivor(gh, pr, names, trail, probed, refused, log, replies=replies)
                return sha, outcome

        # Probe branch: fires on rollup-only or no-change
        if kind == "rollup-only" or last == "no-change":
            # Budget check before the probe
            remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
            if remaining < _CI_FIX_MIN_ITER_SECS:
                log(f"phase7 ci-fix: wall-clock budget exhausted ({int(remaining)}s left)")
                break
            if probed:
                break
            probed = True
            allow, why = baseline_guard.probe_decision(gh, pr, sha)
            if not allow:
                if why == "update-baselines-label":
                    baseline_guard.maybe_refire(gh, pr, sha, log)
                log(f"phase7 ci-fix rerun probe skipped: reason={why} sha={str(sha)[:8]}")
                break
            all_red_names = list(outcome.failed)
            refs = cifix.failed_job_refs(gh.pr_checks_json(pr), all_red_names)
            rerun_ok: dict[str, bool] = {}
            for run_id, _job_id in refs.values():
                if run_id not in rerun_ok:
                    rerun_ok[run_id] = gh.run_rerun_failed(run_id)
            rerun_names = {n for n, (run_id, _job_id) in refs.items() if rerun_ok[run_id]}
            # Re-watch
            if mode != "replay":
                for _ in range(10):
                    time.sleep(15)
                    fresh = gh.pr_checks_json(pr)
                    probed_names_set = set(all_red_names)
                    if any(c.get("name") in probed_names_set
                           and c.get("state") != "FAILURE" for c in fresh):
                        break
                remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
                _log_ci_wait(log, sha, None)
                probe_outcome = ciwatch.watch_live(
                    worktree, pr, timeout=max(300, int(remaining - 120)))
            else:
                if queue:
                    e = queue.pop(0)
                    probe_outcome = ciwatch.CiOutcome(
                        e["exit"], e.get("failed", []), "replay rewatch")
                else:
                    probe_outcome = ciwatch.CiOutcome(-1, [], "replay: ci_fix_rewatch exhausted")
            probe_kind, probe_names = cifix.triage(probe_outcome.failed
                                                   if probe_outcome.exit_code == 8 else [])
            if probe_outcome.exit_code == 8:
                probe_result = "still-red"
            elif probe_outcome.exit_code == 0:
                probe_result = "flaky-green"
            else:
                probe_result = "indeterminate"
            log(f"phase7 ci-fix rerun probe: outcome={probe_result} "
                f"sha={str(sha)[:8]} failed={list(probe_outcome.failed) if probe_outcome.exit_code == 8 else []}")
            if probe_outcome.exit_code == 0:
                try:
                    gh.post_review_summary(pr, cifix.FLAKY_TITLE,
                                           cifix.flaky_comment(all_red_names))
                except (HarnessError, OSError, subprocess.SubprocessError):
                    pass
                return sha, probe_outcome
            if probe_outcome.exit_code != 8:
                return sha, probe_outcome
            # Probe still red — continue loop. When the attempt changed nothing, remember its
            # reds, so the stop below can skip a second paid attempt on the same ones. A
            # refused body proposal keeps its retry: the fixer can correct the body it wrote.
            outcome = probe_outcome
            if last == "no-change" and not any(a == attempt for a, _r, _t in refused):
                given_up = (sha, set(names), attempt)
            last = None
            continue

        # Ceiling and budget
        stop_why = plan_guard.cifix_stop(llm) or plan_guard.standing_stop(gh)
        if stop_why:
            log(f"phase7 ci-fix: attempt {attempt + 1} skipped - {stop_why}")
            break
        if attempt >= cifix.MAX_CI_FIX_ATTEMPTS:
            break
        remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
        if remaining < _CI_FIX_MIN_ITER_SECS:
            log(f"phase7 ci-fix: wall-clock budget exhausted ({int(remaining)}s left)")
            break

        # Merged mid-run: GitHub already merged this PR, so a fix attempt is moot.
        merged = _pr_merged_now(gh, pr, log, "before")
        if merged is not None:
            _raise_merged_mid_fix(log, merged, attempt + 1, "before",
                                  "no ci-fix LLM call spent")

        # Sync to remote head (live only)
        if mode != "replay":
            r = _reconcile_or_restart(git, gh, log, pr, sha, worktree, "phase7", stacked_restarts=stacked_restarts)  # ci-fix loop
            if r.action == "diverged":
                _fail_closed_on_divergence(gh, log, pr, "phase7", r.evidence, disarm=True,
                                           kind=r.error_kind)
            if r.action == "synced":
                sha = r.remote_sha

        # One-shot dependency catch-up: a bun advisory master already fixed clears on
        # a rebase, so try that before paying for an Opus attempt.
        if mode != "replay" and not dep_caught_up and cifix_ship.bun_audit_failed(names):
            dep_caught_up = True
            git.fetch_base("origin/master")
            if not cifix_ship.master_dep_files_changed(worktree):
                log("phase7 ci-fix: bun audit red; master has no package.json/bun.lock "
                    "change since merge-base - no catch-up")
            else:
                try:
                    _refresh_and_reprove(git, log, "phase7-dep", _DEP_CATCHUP_KEY)
                    if before_push:
                        before_push()      # armed PR: disarm before the dep catch-up push
                    sha = _push_with_gate_fix(
                        git, log, "phase7", llm=llm, worktree=worktree, out_dir=out_dir,
                        res=res, gh=gh,
                        pr=(pr if isinstance(git, LiveGit) else None)) or git.head()
                except HarnessError as e:
                    if e.kind in (*gitutil.REMOTE_HEAD_KINDS, "secret-scan"):
                        raise
                    if _cifix_plan_rows_refused(e, log):
                        last = "plan-rows"
                        trail.append("dep catch-up: plan-rows")
                        continue
                    last = _phase7_stop(log, trail, 0, sha, "catchup", e)
                    break
                res.ci_head = sha
                outcome, sha = _phase7_rewatch(gh, log, res, worktree, pr, sha,
                                               out_dir, run_started,
                                               stacked_restarts=stacked_restarts)
                trail.append(f"dep catch-up: "
                             f"{'green' if outcome.exit_code == 0 else 'still-red'}")
                log(f"phase7 ci-fix dep catch-up: exit={outcome.exit_code} "
                    f"failed={outcome.failed} sha={str(sha)[:8]}")
                continue

        # Restarted-check gate: a failed check whose job restarted or reran may no
        # longer be red. Re-read CI once per attempt slot before paying for an attempt.
        checks = gh.pr_checks_json(pr)
        unsettled_names = cifix.unsettled_refs(checks, names) if mode != "replay" else []
        if unsettled_names:
            if rederived_for == attempt:
                note = (f"ci-fix skipped - {', '.join(unsettled_names)} still restarted "
                        f"or rerunning after a re-read; {attempt} LLM attempt(s) spent")
                log(f"phase7 {note}")
                trail.append(note)
                break
            rederived_for = attempt
            outcome = _rederive_unsettled(log, worktree, pr, sha, outcome,
                                          unsettled_names, run_started)
            continue

        # No-change stop: the merged, remote-head and restarted-check gates above have run,
        # so these are finished reds on the commit the fixer already gave up on.
        if given_up and given_up[0] == sha and set(names) <= given_up[1]:
            reran = [n for n in names if n in rerun_names]
            not_rerun = [n for n in names if n not in rerun_names]
            note = f"ci-fix stopped - attempt {given_up[2]} changed nothing"
            if reran:
                note += f"; still red after a rerun: {', '.join(reran)}"
            if not_rerun:
                note += f"; still red, not rerun: {', '.join(not_rerun)}"
            note += f"; {attempt} LLM attempt(s) spent"
            log(f"phase7 {note}")
            trail.append(note)
            break

        # Fix attempt
        fix_dir = os.path.join(out_dir, f"ci-fix-{attempt + 1}")
        os.makedirs(fix_dir, exist_ok=True)

        diff_path = os.path.join(fix_dir, "diff.patch")
        try:
            with open(diff_path, "w") as fh:
                fh.write(git.diff_vs_base())
        except OSError:
            diff_path = ""

        log_paths: dict[str, str] = {}
        full_log_paths: dict[str, str] = {}
        refs = cifix.failed_job_refs(checks, names)
        stuck: list[str] = []
        wait_left = _LOG_WAIT_SECS
        for name, (run_id, job_id) in refs.items():
            safe_name = re.sub(r"[^A-Za-z0-9]+", "-", name)
            log_dest = os.path.join(fix_dir, f"{safe_name}.log")
            full_dest = os.path.join(fix_dir, f"{safe_name}.full.log")
            ok, wait_left = _fetch_failed_log(gh, log, run_id, job_id, log_dest,
                                              wait_left=wait_left, run_started=run_started,
                                              full_dest=full_dest)
            if ok:
                log_paths[name] = log_dest
                if os.path.exists(full_dest):
                    full_log_paths[name] = full_dest
            else:
                stuck.append(name)
        if stuck:
            note = (f"ci-fix skipped - CI log still in progress for {', '.join(stuck)} "
                    f"after {_LOG_WAIT_SECS}s; {attempt} LLM attempt(s) spent")
            log(f"phase7 {note}")
            trail.append(note)
            break
        attempt += 1

        stage = "llm"
        try:
            remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
            reply = ""
            reanchor_report = _cifix_reanchor_report(res, worktree)
            carveout = rules_budget_carveout.snapshot(names, git, worktree)
            log(f"phase7 ci-fix attempt {attempt}: rules-budget carve-out "
                + (f"active for {', '.join(sorted(carveout.in_diff))}" if carveout.active
                   else f"inactive ({carveout.reason})"))
            reply = llm.call_tooled("ci-fix", cifix.CI_FIX_MODEL,
                                    cifix.ci_fix_prompt(pr, attempt, names, log_paths,
                                                        diff_path, trail,
                                                        dep_advisory=cifix_ship.bun_audit_failed(names),
                                                        proposal_path=os.path.join(
                                                            fix_dir, cifix_ship.PROPOSAL_FILENAME),
                                                        rules_carveout=(tuple(sorted(carveout.in_diff))
                                                                        if carveout.active else ()),
                                                        full_log_paths=full_log_paths,
                                                        reanchor_rows=reanchor_report),
                                    cwd=worktree or ".", allowed_tools=cifix.CI_FIX_ALLOWED_TOOLS,
                                    denied_tools=cifix.CI_FIX_DENIED_TOOLS, add_dirs=(fix_dir,),
                                    timeout=int(min(TOOLED_TIMEOUT, remaining / 2)))
            remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
            merged = _pr_merged_now(gh, pr, log, "during")
            if merged is not None:
                _raise_merged_mid_fix(log, merged, attempt, "during",
                                      "ci-fix edits left uncommitted in the worktree; "
                                      "not committed and not shipped")
            stage = "commit"
            new = _commit_with_gate_fix(git, worktree,
                    cifix.CI_FIX_COMMIT_MSG.format(n=attempt), log, phase="phase7",
                    llm=llm, res=res, ledger=True)
        except HarnessError as e:
            if e.kind in (*gitutil.REMOTE_HEAD_KINDS, _PR_MERGED_MID_FIX, "secret-scan"):
                raise
            last = _phase7_stop(log, trail, attempt, sha, stage, e)
            break
        # Rows the plan guard kept as re-anchored during this attempt (backlog#2441).
        rows_done = plan_guard.take_reanchored(llm)

        # PR-body proposal: the agent may not run `gh pr edit`; the harness judges the
        # proposal and applies only a body that leaves every waiver and attestation alone.
        body_applied, baseline = False, None
        proposal = cifix_ship.read_proposal(fix_dir)
        if proposal is not None:
            _md_round_start = gh.pr_body_fresh() or ""
            verdict = cifix_ship.judge_proposal(_md_round_start, proposal,
                                                signature=_body_signature)
            if verdict.action == "refuse":
                log(f"phase7 ci-fix: body proposal refused ({verdict.reason})")
                refused.append((attempt, verdict.reason, proposal or ""))
                if verdict.plan_checks_changed:
                    plan_guard.note_refusal(llm)
            elif verdict.action == "apply":
                baseline = cifix_ship.meta_run_id(gh.pr_checks_json(pr))
                # The fixer's body may drop or lower the Merge danger line; re-apply the floor.
                gh.pr_edit_body(pr, _merge_danger_body(verdict.body, worktree,
                                                       git.diff_vs_base(), log, "phase7",
                                                       state_dir=md_state_dir, slug=slug,
                                                       round_start_body=_md_round_start))
                body_applied = True
                log("phase7 ci-fix: body proposal applied")

        _plan_guard_hold_now(gh, pr, log)

        if new == "" and body_applied:
            # Body-only round: the head did not move, so wait for a Meta checks run
            # newer than the edit. sha and res.ci_head stay as they are.
            meta = cifix_ship.wait_for_fresh_meta_run(
                lambda: gh.pr_checks_json(pr), baseline,
                deadline=run_started + _CI_FIX_WALL_BUDGET_SECS - 120)
            others = [n for n in outcome.failed if n != cifix_ship.META_CHECK_NAME]
            if meta == "indeterminate":
                outcome = ciwatch.CiOutcome(-1, [], "phase7: fresh Meta checks run not observed")
                last = "body-unconfirmed"
            else:
                if meta == "red":
                    others.append(cifix_ship.META_CHECK_NAME)
                outcome = ciwatch.CiOutcome(8 if others else 0, others,
                                            "phase7 body-only re-watch")
                last = "still-red" if others else "body-fixed"
        elif new == "" and not rows_done:
            last = "no-change"
            _keep_reply(replies, attempt, "no-change", reply)
        else:
            # A re-anchor with no code diff joins the push and re-watch below: it pushes
            # only a commit an earlier refused push left local, then rewrites the
            # plan-checks block so Plan checks re-runs on the re-anchored rows.
            gate_hits = cifix.ci_fix_denied_edits(git.changed_files(f"{new}^")) if new else []
            if gate_hits and rules_budget_carveout.permit(gate_hits, carveout, worktree,
                                                          new, log):
                gate_hits = []
            if gate_hits:
                last = "error:gate-path-edit"
                _keep_reply(replies, attempt, "error:gate-path-edit", reply)
                log(f"phase7 ci-fix: gate-path edit detected in fix commit {new[:12]}; "
                    "commit is LOCAL and unpushed; the next bin/post-plan-now run ships it")
                log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
                    f"outcome={last} sha={str(sha)[:8]}")
                trail.append(f"attempt {attempt}: {last}")
                break
            else:
                head_before = git.head()
                pre_push_head = new or head_before
                try:
                    if new or head_before != sha:
                        if before_push:
                            before_push()      # armed PR: disarm before the ci-fix push
                        pushed = _push_with_gate_fix(
                            git, log, "phase7", llm=llm, worktree=worktree,
                            out_dir=out_dir, res=res, gh=gh,
                            pr=(pr if isinstance(git, LiveGit) else None))
                        # Only a head the push path moved (catch-up rebase, ADR draft)
                        # replaces the fix commit's own sha.
                        sha = pushed if pushed and pushed != head_before else pre_push_head
                        _plan_guard_hold_now(gh, pr, log)   # a push-time gate fix can trip it
                except HarnessError as push_err:
                    if push_err.kind in (*gitutil.REMOTE_HEAD_KINDS, "secret-scan"):
                        raise
                    if _cifix_plan_rows_refused(push_err, log):
                        last = "plan-rows"
                        _keep_reply(replies, attempt, last, reply)
                        log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
                            f"outcome={last} sha={str(sha)[:8]}")
                        trail.append(f"attempt {attempt}: {last}")
                        continue
                    last = _phase7_stop(log, trail, attempt, sha, "push", push_err,
                                         local_sha=new or head_before)
                    break
                if rows_done:
                    log(f"phase7 ci-fix: re-anchored plan rows {', '.join(rows_done)}; "
                        "rewriting the plan-checks block")
                    _plan_checks_step(gh, getattr(res, "plan", None), worktree, pr,
                                      mode != "replay", log, fixture)
                if sha != pre_push_head:
                    log(f"phase7 ci-fix: push caught up to origin/master; "
                        f"head {str(pre_push_head)[:8]} -> {str(sha)[:8]}; re-watching CI")
                remaining = _CI_FIX_WALL_BUDGET_SECS - (time.time() - run_started)
                if mode != "replay" and remaining - 120 < _CI_FIX_REWATCH_FLOOR_SECS:
                    res.ci_head = sha
                    last = "pushed-unwatched"
                    log(f"phase7 ci-fix: wall-clock budget exhausted after push "
                        f"({int(remaining)}s left); CI on {str(sha)[:8]} not re-watched")
                    log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
                        f"outcome={last} sha={str(sha)[:8]}")
                    trail.append(f"attempt {attempt}: {last}")
                    break
                res.ci_head = sha
                # Re-watch
                if mode != "replay":
                    bg = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                                        timeout=int(remaining - 120),
                                                        verify_head=True)
                    try:
                        _log_ci_wait(log, sha, bg)
                        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                                         timeout=int(remaining - 120),
                                                         verify_head=True,
                                                         allow_stacked_child=(stacked_restarts == 0))
                    finally:
                        ciwatch.reap_background_watch(bg)
                    if outcome.stacked_child is not None:
                        _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, prior_sha=sha)
                    if outcome.diverged:
                        _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence,
                                                   disarm=True, kind=outcome.error_kind)
                    if outcome.head_sha and outcome.head_sha != sha:
                        sha = outcome.head_sha
                        res.ci_head = sha
                else:
                    if queue:
                        e = queue.pop(0)
                        outcome = ciwatch.CiOutcome(e["exit"], e.get("failed", []),
                                                    "replay rewatch")
                    else:
                        outcome = ciwatch.CiOutcome(-1, [], "replay: ci_fix_rewatch exhausted")

                new_kind, _ = cifix.triage(outcome.failed if outcome.exit_code == 8 else [])
                if new == "":
                    last = "re-anchored"
                    _keep_reply(replies, attempt, last, reply)
                elif outcome.exit_code != 8:
                    last = "fixed"
                else:
                    last = "still-red"

        log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
            f"outcome={last} sha={str(sha)[:8]}")
        trail.append(f"attempt {attempt}: {last}")

    # 6. Survivors
    survivors_kind, survivors = cifix.triage(outcome.failed if outcome.exit_code == 8 else [])
    if outcome.exit_code != 8:
        survivors = []
    else:
        survivors = survivors or list(outcome.failed)
    if survivors:
        _post_ci_survivor(gh, pr, survivors, trail, probed, refused, log, replies=replies)
    log(f"phase7 ci-fix: ceiling reached - {attempt} attempt(s), survivors={survivors}")
    return sha, outcome


def _rearm_after_ci_fix(git, gh, llm, log, res, state, inputs, decision, outcome, *,
                        worktree, pr, sha, live, fixture, out_dir, state_dir, slug,
                        flag, post_sticky, plan=None, master_sha=None):
    """Phase 7: re-run Phase 6.5's arming decision after the fix loop turned CI green.

    Same ArmInputs, same evaluate(). Only (15), (16), (17), the JSB parity lane verdict
    (parity_lane, ADR-0292) and current_tree are refreshed, and only when the head tree is
    the one Phase 6.5 reviewed. Never clears on UNKNOWN.
    """
    rc = _post_fix_meta_checks(worktree, pr, flag, live=live, fixture=fixture, log=log)
    cur_tree = git.head_tree()
    if not live and (fixture or {}).get("current_tree"):
        cur_tree = fixture["current_tree"]        # replay-only seam, parity with Phase 6.5
    if cur_tree != inputs.current_tree:
        log(f"phase7 re-arm: REFUSED — fix loop moved HEAD tree {inputs.current_tree[:12]} -> "
            f"{cur_tree[:12]}; review/conformance/fidelity evidence is for the old tree; "
            "hold stands")
        res.rearm = {"outcome": "refused-tree-moved", "post_fix_meta_rc": rc,
                     "tree_65": inputs.current_tree, "tree_now": cur_tree}
        return decision
    gb = gate_backtest_result(worktree or ".", git.diff_vs_base(), pr=pr, live=live,
                              fixture=fixture, log=log)
    new = dataclasses.replace(
        inputs, current_tree=cur_tree,
        meta_checks_status=meta_checks_clearance(flag, rc),
        failed_checks=sorted(set(outcome.failed or [])),
        gate_backtest_status=gb.status, gate_backtest_reason=gb.reason,
        parity_lane=parity_lane.arm_input_value(worktree or ".", git.branch(), git.conformance_files))
    nd = evaluate(new)
    res.arm = nd
    log("phase7 re-arm: " + ("ARMED" if nd.armed else
                             "HELD — " + "; ".join(f"({c.number}) {c.reason or c.name}"
                                                   for c in nd.holds)))
    res.rearm = {"outcome": "armed" if nd.armed else "held", "post_fix_meta_rc": rc,
                 "holds": [c.number for c in nd.holds]}
    if callable(post_sticky):
        post_sticky(nd, f"CI: green after Phase 7 fix loop on {(sha or '')[:8]}; "
                        "review notes re-evaluated on the reviewed tree", "phase7 re-arm")
    # The holds above are advisory. The fix push disarmed the PR; re-arm it only when the
    # slim reviewer passes the current head. AFTER the sticky re-post: merge-digest-notify
    # reads the last marker.
    slim_now = _slim_state(git, gh, llm, worktree, plan, res, pr, log)
    res.rearm["armed"] = _arm_open_pr(
        gh, pr, log, verdict=_slim_terminal(res), source="slim-review", slim=slim_now)
    state.checkpoint("arm", res)
    return nd


def _should_resolve_behind(live: bool, pr, decision, outcome) -> bool:
    """Call-site predicate for the Phase 7 BEHIND-resolution entry guard.

    Every opened PR is armed, so `decision` no longer gates it.
    """
    return bool(live and pr and outcome.exit_code == 0)


UNFIXED_FINDINGS_LABEL = "maintenance"
PR_URL_PREFIX = "https://github.com/a-jay85/IBL5/pull/"
GOLDEN_LINE_RE = re.compile(r"^[ \t]*golden-change:", re.IGNORECASE | re.MULTILINE)


def _unfixed_finding_items(res: RunResult, inputs) -> list[str]:
    """The slim reviewer's important findings. Nits and a degraded seat file nothing.

    A jsb-native check with no answer yet files nothing either: a later run settles it, and
    nothing would close the issue. It still holds the merge, because `_slim_hold` reads the
    record itself.
    """
    important = (res.slim_review or {}).get("important") or []
    return [i for i in important if not jsb_proof.is_transient_finding(i)]


def _file_unfixed_findings(gh, res: RunResult, inputs, pr, log) -> int | None:
    """File (or refresh) one backlog issue holding this PR's unfixed findings.

    No items means no issue. A failed filing logs and never blocks arming: the
    findings comment on the PR already holds them.
    """
    try:
        items = _unfixed_finding_items(res, inputs)
    except Exception as exc:  # advisory: never blocks the arm
        log(f"phase6.5 unfixed findings: unreadable ({type(exc).__name__}: {exc})")
        return None
    if not items:
        return None
    title = f"Unfixed review findings from PR #{pr}"
    body = (f"{PR_URL_PREFIX}{pr}\n\n"
            "Post-plan's slim reviewer flagged these important findings, and auto-merge "
            "stays off until they are fixed or a human arms it.\n\n" + "\n".join(f"- {i}" for i in items) + "\n")
    try:
        n = gh.followup_upsert(title, body, UNFIXED_FINDINGS_LABEL)
    except Exception as exc:  # advisory: never blocks the arm
        log(f"phase6.5 unfixed findings: filing FAILED ({type(exc).__name__}: {exc})")
        return None
    log(f"phase6.5 unfixed findings: {len(items)} item(s) in backlog issue {n}")
    return n


def _slim_plan_text(plan) -> str:
    """The plan file's text for the slim reviewer, or empty for a plan-blind run."""
    path = plan.path if (plan and getattr(plan, "found", False)) else None
    if not path:
        return ""
    try:
        with open(path, encoding="utf-8") as fh:
            return fh.read()
    except OSError:
        return ""


def _slim_hold(gh, pr, res, log) -> bool:
    """True when the slim reviewer holds auto-merge on `pr`.

    With this run's record, hold on an important finding or a degraded seat. Without
    one, read the last slim hold line from the sticky this gh identity posted. An
    unreadable sticky holds. A sticky with no slim line (posted before the seat existed)
    leaves the hold to the plan-fidelity verdict on the same sticky.
    """
    if res is not None and getattr(res, "slim_review", None):
        return bool(res.slim_review.get("important")) or \
            bool(res.slim_review.get("degraded"))
    try:
        reader = getattr(gh, "pr_arm_sticky_body", None) or gh.pr_sticky_body
        body = (reader(pr) or "").replace("\r\n", "\n")
    except Exception as exc:  # noqa: BLE001 - an unreadable sticky holds (fail-closed)
        log(f"slim-hold: sticky unreadable; holding ({type(exc).__name__})")
        return True
    matches = slim_review.HOLD_LINE_RE.findall(body)
    if not matches:
        return False
    important, degraded = matches[-1]
    return int(important) > 0 or degraded == "1"


_PMR_LIB = os.path.join(HARNESS_ROOT, "..", "..", "bin", "lib", "post-merge-rows.sh")
# The after-merge prose branch of bin/check-post-merge-recipe, run on a candidate body.
_PROSE_GATE_SH = ('source "$1" || exit 2; w=0; pmr_waiver "$2" || w=$?; '
                  '[ "$w" -eq 0 ] && exit 0; [ "$w" -eq 2 ] && exit 1; '
                  '[ -n "$(pmr_rows "$2")" ] && exit 0; '
                  'pmr_prose_hits "$2" > /dev/null && exit 1; exit 0')


def _trips_after_merge_prose_gate(body: str) -> bool:
    """True when `body` would fail bin/check-post-merge-recipe's after-merge prose check.

    The required Meta checks job runs that gate on every body edit, and the seat's Watch
    row is free text. Uses the gate's own bash lib so the regex has one home. Fails closed:
    a check that cannot run counts as a hit.
    """
    try:
        with tempfile.NamedTemporaryFile("w", suffix=".md", delete=False) as fh:
            fh.write(body.replace("\r", ""))
            path = fh.name
        try:
            rc = subprocess.run(["bash", "-c", _PROSE_GATE_SH, "prose-gate", _PMR_LIB, path],
                                capture_output=True, timeout=30).returncode
        finally:
            with contextlib.suppress(OSError):
                os.unlink(path)
    except (OSError, subprocess.SubprocessError):
        return True
    return rc != 0


def _clear_pr_body_digest(gh, pr, cur, why, log) -> str:
    """Remove an earlier run's digest block from the PR body. Returns skipped|cleared."""
    new = remove_merge_digest(cur)
    if new == cur or not new.strip():
        # No block to clear, or the body is only the block; never write a blank body.
        log(f"phase6.5: {why}; PR body digest left as is")
        return "skipped"
    gh.pr_edit_body(pr, new)
    log(f"phase6.5: {why}; stale PR body digest removed")
    return "cleared"


def _upsert_pr_body_digest(gh, pr, rec, rows, fid, log) -> str:
    """Write the merge digest into the PR body.

    Returns skipped|unchanged|updated|cleared|failed. When this run's seat gave no usable
    digest, or the prose gate rejects it, the block an earlier run left behind is removed.
    The block does not record its head, so that includes a block from the same head.
    A record with no degraded reason on itself or its digest says nothing bad about the older
    block, so the block stays.

    Advisory: never raises and never touches the verdict, the hold or arming.
    """
    dg = (rec or {}).get("digest")
    digest_usable = bool(rows) and isinstance(dg, dict) and not dg.get("degraded")
    digest_stale = bool((rec or {}).get("degraded")) or (
        isinstance(dg, dict) and bool(dg.get("degraded")))
    if not digest_usable and not digest_stale:
        log("phase6.5: merge digest unavailable; PR body digest left as is")
        return "skipped"
    try:
        cur = gh.pr_body_fresh() or ""
        if not cur.strip():
            # A failed read comes back blank; writing would replace the whole body.
            log("phase6.5: PR body read came back empty; PR body digest left as is")
            return "skipped"
        if not digest_usable:
            return _clear_pr_body_digest(gh, pr, cur, "merge digest unavailable", log)
        new = upsert_merge_digest(
            cur, render_merge_digest(fidelity.digest_rows_for_display(rows, fid)))
        if new == cur:
            return "unchanged"
        if _trips_after_merge_prose_gate(new) and not _trips_after_merge_prose_gate(cur):
            gate_why = ("merge digest would fail the after-merge prose gate "
                        "(bin/check-post-merge-recipe)")
            return _clear_pr_body_digest(gh, pr, cur, gate_why, log)
        gh.pr_edit_body(pr, new)
        log("phase6.5: PR body merge digest updated")
        return "updated"
    except Exception as exc:  # noqa: BLE001 - the PR-body digest is advisory
        log(f"phase6.5: PR body digest write FAILED ({type(exc).__name__}); continuing")
        return "failed"


def _slim_state(git, gh, llm, worktree, plan, res, pr, log) -> dict:
    """The slim reviewer's hold for the current head: {"held", "important", "degraded", "why"}.

    With this run's record, a commit pushed after the review (Phase 5.5 remediation, the
    Phase 7 CI fix) gets a slim review of the files it changed before the record counts.
    A clean delta review moves the record's head forward, so a later arm site does not
    review the same commits again. Its findings join the record. An unknown reviewed head
    or a failed delta review holds. Without a record, read the sticky's slim line.
    Never raises.
    """
    rec = getattr(res, "slim_review", None) if res is not None else None
    if not rec:
        held = bool(pr) and _slim_hold(gh, pr, None, log)
        return {"held": held, "important": 0, "degraded": False,
                "why": "slim hold line on the last sticky" if held else ""}
    if not (rec.get("important") or rec.get("degraded")):
        try:
            head = git.head()
            reviewed = rec.get("head")
            if reviewed is None:
                raise HarnessError("slim-delta", "reviewed head unknown")
            if reviewed != head:
                files = sorted(filter(None, subprocess.run(
                    ["git", "-C", worktree or ".", "diff", "-z", "--name-only", reviewed, head],
                    capture_output=True, text=True, check=True, timeout=60
                ).stdout.split("\0")))
                delta = _delta_files_review(git, gh, llm, worktree, plan, files, log,
                                            tag="post-review", pr=pr)
                rec["important"] = list(rec.get("important") or ()) + delta["findings"]
                if delta["degraded"]:
                    rec["degraded"] = "post-review delta review degraded"
                else:
                    rec["head"] = head
        except Exception as exc:  # arming must never crash a finished run
            log(f"slim-review: post-review delta FAILED ({type(exc).__name__}); holding")
            rec["degraded"] = f"post-review delta failed ({type(exc).__name__})"
    important = len(rec.get("important") or ())
    degraded = bool(rec.get("degraded"))
    why = ("slim review degraded" if degraded
           else f"slim review found {important} important finding(s)" if important else "")
    return {"held": bool(important or degraded), "important": important,
            "degraded": degraded, "why": why}


def _golden_change_reason(inputs, branch: str) -> str | None:
    """The `Golden-change:` reason post-plan can vouch for, or None without one.

    Order: the plan's `golden_change:` reason word for word, then a trace-pinned lift, then a
    parity-lane lift, then a golden token an older plan named in `hold_trigger:`. A plan reason
    the Meta checks guard would reject (`golden_reason_usable`) falls through to the next one.
    """
    golden, jsb = _armable_mod._golden_flags(inputs)
    if not (golden or jsb):
        return None
    if golden_reason_usable(getattr(inputs, "golden_change", "")):
        return inputs.golden_change
    if _armable_mod.trace_pinned_lifts(inputs):
        return f"trace-pinned evidence engine/trace-evidence/{branch}.json"
    if _armable_mod.parity_lane_lifts(inputs):
        return f"JSB parity lane branch {branch}"
    token = getattr(inputs, "legacy_golden_token", "") or ""
    if token:
        return f"plan declares hold_trigger {token}"
    return None


def _write_golden_change_line(gh, git, inputs, pr, log) -> bool:
    """Append one `Golden-change:` line to the PR body when a golden or capture file changed
    and `_golden_change_reason` gives a reason. Meta checks' Golden-change guard reads the
    line. With no reason nothing is written, and Meta checks stays red."""
    try:
        reason = _golden_change_reason(inputs, git.branch())
        if reason is None:
            return False
        current = gh.pr_body() or ""
        if GOLDEN_LINE_RE.search(current):
            return False
        gh.pr_edit_body(pr, current.rstrip("\n") + "\n\n" + plain_brackets(f"Golden-change: {reason}\n"))
    except Exception as exc:  # the guard stays red; a human adds the line
        log(f"phase6.5 golden-change line: FAILED ({type(exc).__name__}: {exc})")
        return False
    log(f"phase6.5 golden-change line: written ({reason})")
    return True


def _sticky_review_key(gh, pr, reviewed_tree, log) -> tuple[str, str] | None:
    """The (head tree, PR diff fingerprint) key for a freshly composed sticky, or None.

    `review_done.py settle` compares it with the current head to tell a held sticky from
    one that newer code superseded. The key is written only when the head tree still equals
    the tree the review read; otherwise, or on any read failure, the sticky is written with
    no key, which the settle step treats as a legacy sticky and holds on. Never raises."""
    reader = getattr(gh, "pr_review_done_inputs", None)
    if reader is None:
        return None
    try:
        inputs = reader(pr, None)
        if inputs.get("current_tree") != reviewed_tree:
            return None
        tree, fp = inputs["current_tree"], inputs["current_fp"]
        for v in (tree, fp):
            if not isinstance(v, str) or not re.fullmatch(r"[0-9a-f]{40}", v):
                return None
        return (tree, fp)
    except Exception as exc:  # noqa: BLE001 - a missing key only makes the sticky hold
        log(f"sticky key: read FAILED for PR #{pr} ({type(exc).__name__}); "
            f"sticky written without a key")
        return None


def _write_sticky(gh, pr, body: str, log) -> str:
    """Write the sticky, then re-run All checks settled for the PR (ADR-0328 addendum
    2026-12-15). A write error propagates as before. A failed dispatch is logged only.
    Returns what `gh.pr_sticky_verdict` returned.

    The whole body is masked here, because callers add reasons and review text of any length.
    The harness's own marker text is scanned and kept (harness/sticky_mask.py).
    A scan that ran masks every finding it can place, also when another one has no place.
    Only when the scan did not run at all is the body posted with just the token patterns
    masked: withholding it would drop the hold lines that keep a held PR from merging."""
    try:
        body = sticky_mask.mask(body)
    except secret_scan.SecretNotLocated as exc:
        body = exc.masked
        log(f"sticky: one finding has no place in the text for PR #{pr}; every other one is masked")
    except secret_scan.ScanUnavailable as exc:
        body = sticky_mask.redact(body)
        log(f"sticky: secret scan could not run for PR #{pr} ({exc}); token patterns masked only")
    result = gh.pr_sticky_verdict(pr, body)
    dispatch = getattr(gh, "dispatch_settle", None)
    if dispatch is None:
        return result  # test fakes; the real client has the method (pinned by a test)
    try:
        dispatch(pr)
        log(f"resettle: dispatched all-checks-settled.yml for PR #{pr}")
    except Exception as exc:  # noqa: BLE001 - a finished run must not crash here
        log(f"resettle: dispatch FAILED for PR #{pr} ({type(exc).__name__}); "
            f"the next settle trigger is the backstop")
    return result


def _mark_sticky_slim_held(gh, pr, log, important: int, degraded: bool, *,
                           newer_code: bool = False) -> str | None:
    """Raise the posted sticky's slim hold line, so a later run's `_slim_hold` keeps the hold.

    Only ever raises the counts; a sticky with no slim line gets one. A raised count comes
    from a later review, so the `sticky-fp` key of the older review is dropped: a sticky
    with no key holds on any tree (ADR-0332 addendum 2026-12-15). `newer_code` says the
    finding is on code pushed after the sticky, so the key goes even when the posted counts
    already cover it. Returns the body it wrote, or None when it wrote nothing. Never raises.
    """
    try:
        reader = getattr(gh, "pr_arm_sticky_body", None) or gh.pr_sticky_body
        body = (reader(pr) or "").replace("\r\n", "\n")
        if not body:
            log(f"arm: no sticky to mark held on PR #{pr}")
            return None
        matches = list(slim_review.HOLD_LINE_RE.finditer(body))
        old_imp, old_deg = (int(matches[-1].group(1)), matches[-1].group(2) == "1") \
            if matches else (0, False)
        covered = important <= old_imp and (old_deg or not degraded)
        keyed = any(ln.startswith(review_done.STICKY_FP_PREFIX) for ln in body.split("\n"))
        if covered and not (newer_code and keyed):
            return None  # the posted line already holds at least this much
        line = slim_review.hold_line({"important": [""] * max(old_imp, important),
                                      "degraded": old_deg or degraded})
        if matches:
            m = matches[-1]
            body = body[:m.start()] + line + body[m.end():]
        else:
            # Readers need the sticky marker on the last line and the verdict word on the
            # last non-blank line above it, so the new line goes above the verdict word.
            lines = body.rstrip("\n").split("\n")
            at = max((i for i, ln in enumerate(lines) if ln.strip() == fidelity.STICKY_MARKER),
                     default=-1)
            verdict_at = next((i for i in range(at - 1, -1, -1) if lines[i].strip()), -1) \
                if at > 0 else -1
            if verdict_at >= 0:
                lines.insert(verdict_at, line)
            elif at == 0:
                lines.insert(0, line)
            else:
                lines.append(line)
            body = "\n".join(lines)
        body = "\n".join(ln for ln in body.split("\n")
                         if not ln.startswith(review_done.STICKY_FP_PREFIX))
        body = body.rstrip("\n") + "\n"
        _write_sticky(gh, pr, body, log)
        return body
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky hold mark FAILED for PR #{pr} ({type(exc).__name__})")
        return None


def _slim_terminal(res) -> str:
    """The slim seat's terminal word: READY, NOT READY, or "" when the seat did not run.

    An important finding or a degraded seat reads NOT READY.
    """
    rec = getattr(res, "slim_review", None) if res is not None else None
    if not rec:
        return ""
    return "NOT READY" if (rec.get("important") or rec.get("degraded")) else "READY"


# Directory of the slim-review done marker that bin/automouse/run reads. Module-level so
# tests monkeypatch it and never touch the real /tmp.
SLIM_DONE_DIR = "/tmp"


def _slim_done_marker_path(pr) -> str:
    return os.path.join(SLIM_DONE_DIR, f"post-plan-slim-review-{pr}.done")


def _write_slim_done_marker(pr, rec: dict | None, log) -> None:
    """Touch the slim-review done marker after a non-degraded review. Never raises.

    A degraded seat writes nothing, so automouse still holds a capped run whose seat failed.
    """
    if not pr or not rec or rec.get("degraded"):
        return
    path = _slim_done_marker_path(pr)
    try:
        with open(path, "a"):
            pass
        os.utime(path, None)
    except OSError as exc:
        log(f"slim-review: done marker write FAILED ({type(exc).__name__}: {exc})")


def _mark_sticky_held(gh, pr, log, reason: str, body: str | None = None) -> None:
    """Rewrite a sticky that still reads as passing, so no later reader arms from it.

    `bin/pr-triage` reads the banner suffix, and rebase-only and the rescue read the
    verdict. The rewrite also drops legacy `pr-ready-holds` lines. Never raises.
    """
    try:
        if body is None:
            body = gh.pr_arm_sticky_body(pr)
        if not fidelity.verdict_allows_arm(fidelity.sticky_arming_verdict(body)):
            return
        lines = [ln for ln in body.splitlines() if not ln.startswith("<!-- pr-ready-holds:")
                 and not ln.startswith(fidelity.ARM_PENDING_PREFIX)]
        at = next((i for i, ln in enumerate(lines) if "· auto-merge " in ln), -1)
        if at >= 0:
            lines[at] = lines[at].replace(fidelity.ARM_PENDING_BANNER, "· auto-merge held")
            lines[at] = lines[at].replace("· auto-merge armed", "· auto-merge held")
        lines[at + 1:at + 1] = ["", fidelity.ARM_HELD_MARKER, f"Auto-merge held: {reason}"]
        _write_sticky(gh, pr, "\n".join(lines) + "\n", log)
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky hold mark FAILED for PR #{pr} ({type(exc).__name__})")


def _banner_at(lines: list[str]) -> int:
    """Index of the sticky's `· auto-merge ` banner line, or -1."""
    return next((i for i, ln in enumerate(lines) if "· auto-merge " in ln), -1)


def _is_plain_held(line: str) -> bool:
    return "· auto-merge held" in line and fidelity.ARM_PENDING_BANNER not in line


def _mark_sticky_unarmed(gh, pr, log, why: str) -> None:
    """Show on the sticky that post-plan did not arm the PR yet (ADR-0351).

    Used for the /pr-review wait and a failed arm call. Neither is a hold, so this
    never writes ARM_HELD_MARKER: the settle path must still read a passing verdict.
    Skips a sticky whose banner reads plain held. Writes only on a change. Never raises.
    """
    try:
        body = gh.pr_arm_sticky_body(pr)
        if not body:
            return
        lines = body.splitlines()
        at = _banner_at(lines)
        if at < 0 or _is_plain_held(lines[at]):
            return
        banner = lines[at].replace("· auto-merge armed", fidelity.ARM_PENDING_BANNER)
        rest = [ln for i, ln in enumerate(lines) if i != at
                and ln != fidelity.ARM_DONE_MARKER
                and not ln.startswith(fidelity.ARM_PENDING_PREFIX)]
        rest[at:at] = [banner, fidelity.ARM_PENDING_PREFIX + why]
        new = "\n".join(rest) + "\n"
        if new != body:
            _write_sticky(gh, pr, new, log)
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky not-armed mark FAILED for PR #{pr} ({type(exc).__name__})")


def _mark_sticky_armed(gh, pr, log) -> None:
    """Restore the armed banner and record the arm with ARM_DONE_MARKER (ADR-0351).

    The marker goes on the line after the banner, so the body's last line stays
    `<!-- pr-ready-verdict -->` for `thr_pick_trusted_sticky`. Skips a sticky whose
    banner reads plain held. Writes only on a change. Never raises.
    """
    try:
        body = gh.pr_arm_sticky_body(pr)
        if not body:
            return
        lines = body.splitlines()
        at = _banner_at(lines)
        if at < 0 or _is_plain_held(lines[at]):
            return
        banner = lines[at].replace(fidelity.ARM_PENDING_BANNER, "· auto-merge armed")
        rest = [ln for i, ln in enumerate(lines) if i != at
                and ln != fidelity.ARM_DONE_MARKER
                and not ln.startswith(fidelity.ARM_PENDING_PREFIX)]
        rest[at:at] = [banner, fidelity.ARM_DONE_MARKER]
        new = "\n".join(rest) + "\n"
        if new != body:
            _write_sticky(gh, pr, new, log)
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky armed mark FAILED for PR #{pr} ({type(exc).__name__})")


def _disarm_quietly(gh, pr, log) -> None:
    """Turn off auto-merge on a PR an earlier run armed. Never raises."""
    armed = getattr(gh, "pr_auto_merge_armed", None)
    try:
        if callable(armed) and armed(pr):
            gh.pr_disable_auto_merge(pr)
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: disarm FAILED for PR #{pr} ({type(exc).__name__}: {exc})")


def _decline_arm(gh, pr, log, reason: str, *, important: int = 0,
                 degraded: bool = False, newer_code: bool = False) -> bool:
    """Leave the PR unarmed: log why, disarm a PR an earlier run armed, mark the sticky
    held. A slim hold also raises the sticky's slim hold line. `newer_code` marks a finding
    on code pushed after the sticky (see `_mark_sticky_slim_held`). Never raises."""
    log(f"arm: HELD PR #{pr}: {reason}; auto-merge not armed, owner review needed")
    _disarm_quietly(gh, pr, log)
    body = _mark_sticky_slim_held(gh, pr, log, important, degraded, newer_code=newer_code) \
        if (important or degraded) else None
    _mark_sticky_held(gh, pr, log, reason, body)
    return False


def _append_sticky_hold(gh, pr, log, reason: str) -> None:
    """Add one `Auto-merge held:` line to a sticky an earlier decline already marked held.

    `_mark_sticky_held` returns early on a held sticky, so a later hold the /pr-review
    settle process cannot re-check (a ci-fix plan-guard hold) would otherwise be lost.
    Only ever adds a hold. No-op without the held marker or with an identical line.
    Never raises.
    """
    try:
        body = (gh.pr_arm_sticky_body(pr) or "").replace("\r\n", "\n")
        lines = body.splitlines()
        new = f"Auto-merge held: {reason}"
        if new in lines:
            return
        marks = [i for i, ln in enumerate(lines) if ln.strip() == fidelity.ARM_HELD_MARKER]
        if not marks:
            return
        at = marks[-1] + 1
        while at < len(lines) and lines[at].startswith("Auto-merge held"):
            at += 1
        lines[at:at] = [new]
        _write_sticky(gh, pr, "\n".join(lines) + "\n", log)
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky hold append FAILED for PR #{pr} ({type(exc).__name__})")


def _decline_arm_relayed(gh, pr, log, reason: str, *, important: int = 0,
                         degraded: bool = False) -> bool:
    """`_decline_arm`, then relay the reason onto an already-held sticky, for a decline
    the /pr-review settle process cannot re-check live. Never raises."""
    _decline_arm(gh, pr, log, reason, important=important, degraded=degraded)
    _append_sticky_hold(gh, pr, log, reason)
    return False


def _arm_open_pr(gh, pr, log, *, verdict: str | None, source: str,
                 slim: dict | None = None) -> bool:
    """Arm the PR only when the slim reviewer does not hold it, the review verdict
    word passes (READY or READY WITH NOTES), and /pr-review has finished on the
    current tree (harness/review_done.py).

    `slim` is `_slim_state`'s result; None reads the sticky's slim hold line. Either hold
    declines through `_decline_arm`, which disarms an earlier arm. A missing /pr-review
    done marker waits: it disarms quietly, marks nothing held and sends no DM, and the
    /pr-review runner's tail arms the PR later. A proven patch-level dependency bump needs no
    marker (harness/boring_bump.py). No-op without a PR.
    Returns True when armed or already armed; False when held, waiting, or the arm call
    failed. Never raises.
    """
    if not pr:
        return True
    # The settle process re-checks every hold live, so its declines add no sticky line.
    decline = _decline_arm if source == "review-done" else _decline_arm_relayed
    blocked = plan_guard.arm_blockers(gh)
    if blocked:
        return _decline_arm_relayed(gh, pr, log, "; ".join(blocked))
    if slim is None:
        held = _slim_hold(gh, pr, None, log)
        slim = {"held": held, "important": 0, "degraded": False,
                "why": "slim hold line on the last sticky" if held else ""}
    if slim["held"]:
        return decline(gh, pr, log, slim["why"], important=slim["important"],
                       degraded=slim["degraded"])
    if not fidelity.verdict_allows_arm(verdict):
        why = f"review verdict {verdict or 'none'} ({source}) does not allow arming"
        # A None verdict comes from the held sticky itself; relaying it would pin that hold.
        return (decline if verdict is not None else _decline_arm)(gh, pr, log, why)
    rd = review_done.gate_state(gh, pr, log)
    if rd["state"] == "hold":
        return _decline_arm(gh, pr, log, rd["why"])
    if rd["state"] == "wait":
        log(f"arm: WAITING PR #{pr}: {rd['why']}; the /pr-review runner arms it")
        _disarm_quietly(gh, pr, log)
        _mark_sticky_unarmed(gh, pr, log, f"waiting for /pr-review ({rd['why']})")
        return False
    armed = getattr(gh, "pr_auto_merge_armed", None)
    try:
        if callable(armed) and armed(pr):
            # bin/post-plan-fleet reads the arm outcome from this line, as from the one below.
            log(f"arm: ARMED PR #{pr} already; auto-merge was on before this step ({source})")
            _mark_sticky_armed(gh, pr, log)
            return True
        gh.pr_merge_auto(pr)
    except Exception as exc:  # arming must never crash a finished run
        log(f"phase7 final arm: FAILED for PR #{pr} ({type(exc).__name__}: {exc})")
        _mark_sticky_unarmed(gh, pr, log, f"the arm call failed ({type(exc).__name__})")
        return False
    log(f"arm: ARMED PR #{pr} on review verdict {verdict} ({source})")
    _mark_sticky_armed(gh, pr, log)
    return True


def _reviewed_head_fp(gh, pr, head, log) -> str | None:
    """The PR diff fingerprint at the head the review started on. None on any failure,
    and for a missing head: a marker never claims a diff nobody reviewed."""
    reader = getattr(gh, "pr_diff_fingerprint", None)
    if reader is None or not re.fullmatch(r"[0-9a-f]{40}", head or ""):
        return None
    try:
        return reader(pr, head)
    except Exception as exc:  # noqa: BLE001 - no fp leaves the tree-only match
        log(f"review-done settle: no diff fingerprint ({type(exc).__name__})")
        return None


_SETTLE_FALLBACK_TAG = "<!-- pr-review-done-source: settle-fallback -->"


def _marker_clears_stale_hold(chosen: dict | None, current_tree: str | None,
                              fallbacks: list[dict]) -> bool:
    """True when the deciding done marker is a review's clean result for the current
    tree: matched on the tree (a diff-fingerprint match does not count), important,
    unanchored and degraded all zero, and not a settle fallback from any run."""
    return (chosen is not None and not any(chosen is f for f in fallbacks)
            and chosen.get("tree") == current_tree
            and chosen.get("important") == 0
            and chosen.get("unanchored") == 0
            and chosen.get("degraded") is False)


def _sticky_without_stale_unanchored_hold(body: str | None) -> str | None:
    """`body` with its held block dropped and its banner flipped to armed, when every
    held line is the unanchored /pr-review reason (review_done.UNANCHORED_HELD_RE).
    None without the held marker, without a held line, or with any other held line,
    so a mixed, unknown or bare `Auto-merge held:` line keeps the hold. Pure."""
    if not body:
        return None
    lines = body.replace("\r\n", "\n").splitlines()
    if not any(ln.strip() == fidelity.ARM_HELD_MARKER for ln in lines):
        return None
    held = [ln for ln in lines if ln.startswith("Auto-merge held")]
    if not held or not all(review_done.UNANCHORED_HELD_RE.fullmatch(ln) for ln in held):
        return None
    out: list[str] = []
    for ln in lines:
        if ln.strip() == fidelity.ARM_HELD_MARKER:
            if out and not out[-1].strip():
                out.pop()
            continue
        if ln.startswith("Auto-merge held"):
            continue
        out.append(ln.replace("· auto-merge held", "· auto-merge armed"))
    return "\n".join(out) + "\n"


def _rewrite_cleared_sticky(gh, pr, log) -> bool:
    """After a review-done arm that ignored a stale unanchored hold, drop the held block
    and flip the banner to armed, so rebase-only and the rescue path keep the arm.

    Re-reads the sticky first. A held line other than the unanchored reason, or a failed
    read, disarms and returns False. A failed write leaves the PR armed and the sticky
    held; it logs and returns True. Never raises.
    """
    try:
        fresh = gh.pr_arm_sticky_body(pr)
    except Exception as exc:  # noqa: BLE001 - fail closed
        log(f"arm: sticky re-read FAILED for PR #{pr} ({type(exc).__name__}); disarming")
        _disarm_quietly(gh, pr, log)
        return False
    cleared = _sticky_without_stale_unanchored_hold(fresh)
    if cleared is None:
        if fidelity.verdict_allows_arm(fidelity.sticky_arming_verdict(fresh)):
            return True
        log(f"arm: HELD PR #{pr}: a hold landed on the sticky during the settle; disarming")
        _disarm_quietly(gh, pr, log)
        return False
    try:
        _write_sticky(gh, pr, cleared, log)
    except Exception as exc:  # the PR stays armed; the next post-plan run rewrites it
        log(f"arm: sticky clear FAILED for PR #{pr} ({type(exc).__name__}); "
            f"PR armed, sticky still reads held")
        return True
    log(f"arm: sticky held block cleared for PR #{pr}")
    return True


def _review_done_settle(gh, pr, *, rc, head, prior, log) -> str:
    """The /pr-review runner tail: write the fallback done marker, then arm, keep
    waiting, or disarm the PR through `_arm_open_pr`. Returns one line. Never raises.

    With no trusted marker for the head the review started on, the fallback marker reads
    `0 0 0` on rc 0 (the skip-trivial paths). It reads `degraded=1` on any nonzero rc, on
    a head-keyed prior-review skip, and when the start head is unknown.

    A PR with no post-plan sticky (hand PRs, the ADR-0223 hotfix lane) is never armed,
    disarmed or marked held here. No slim review read it either, so its fallback marker is
    always `degraded=1`: the status gate then reads REVIEW-HOLD, not a lasting REVIEW-WAIT.
    """
    try:
        sticky = gh.pr_arm_sticky_body(pr)
        no_sticky = sticky is None
    except Exception as exc:  # noqa: BLE001 - an unreadable sticky holds
        _decline_arm(gh, pr, log, f"sticky unreadable ({type(exc).__name__})")
        return "HELD sticky unreadable"
    try:
        inputs = gh.pr_review_done_inputs(pr, head or None)
        markers, fallbacks = [], []
        for comment in inputs["comments"] or []:
            found = review_done.trusted_markers([comment])
            markers += found
            if found and _SETTLE_FALLBACK_TAG in (comment.get("body") or ""):
                fallbacks += found
        current_tree = inputs["current_tree"]
        head_tree = inputs.get("head_tree")
    except Exception as exc:  # noqa: BLE001 - fail-closed
        log(f"review-done settle: inputs unreadable ({type(exc).__name__})")
        if not no_sticky:
            _decline_arm(gh, pr, log, "review-done inputs unreadable")
        return "HELD review-done inputs unreadable"
    target = head_tree or current_tree
    # An unknown start head means nobody can say which tree the review read.
    degraded = rc != 0 or prior or no_sticky or not head_tree
    fp = None
    covered = any(m["tree"] == target for m in markers)
    if target and not covered:
        fp = _reviewed_head_fp(gh, pr, head, log)
        # A newer degraded marker would undo a review that already covers the same diff.
        covered = no_sticky and fp is not None and any(m["fp"] == fp for m in markers)
    if target and not covered:
        try:
            # The tag goes first so the marker stays the last line.
            gh.post_review_done_marker(
                pr, f"{_SETTLE_FALLBACK_TAG}\n"
                    f"{review_done.marker_body(target, 0, 0, degraded, fp=fp)}")
            fallback = {"tree": target, "important": 0, "unanchored": 0,
                        "degraded": bool(degraded), "fp": fp}
            markers.append(fallback)
            fallbacks.append(fallback)
            log(f"review-done settle: fallback marker written for tree {target[:12]} "
                f"(degraded={1 if degraded else 0})")
        except Exception as exc:  # noqa: BLE001 - the gate below waits or holds
            log(f"review-done settle: fallback marker FAILED ({type(exc).__name__})")
    rd = review_done.marker_verdict(current_tree, markers, inputs.get("current_fp"))
    if not review_done.held_marker_unmatchable(markers, inputs.get("current_fp")):
        rd = review_done.live_exemption(rd, gh, pr, markers, inputs["comments"] or [], current_tree, log)
    if no_sticky:
        if rd["state"] == "pass":
            return "SKIP no post-plan sticky; merge path unchanged"
        tag = "HELD" if rd["state"] == "hold" else "WAIT"
        return f"{tag} {rd['why']}; run bin/pr-review-now {pr}"
    if rd["state"] == "wait":
        _disarm_quietly(gh, pr, log)
        return f"WAIT tree moved during the review; run bin/pr-review-now {pr}"
    if rd["state"] == "hold":
        _decline_arm(gh, pr, log, rd["why"])
        return f"HELD {rd['why']}"
    lines: list[str] = []

    def tee(msg: str) -> None:
        lines.append(msg)
        log(msg)

    chosen = review_done.deciding_marker(current_tree, markers, inputs.get("current_fp"))
    cleared = None
    if _marker_clears_stale_hold(chosen, current_tree, fallbacks):
        cleared = _sticky_without_stale_unanchored_hold(sticky)
    if cleared is not None:
        tee(f"review-done settle: stale unanchored hold ignored; clean marker for tree "
            f"{current_tree[:12]}")
    verdict = (fidelity.sticky_arming_verdict(cleared) if cleared is not None
               else _sticky_gate_verdict(gh, pr, tee))
    armed = _arm_open_pr(gh, pr, tee, verdict=verdict, source="review-done")
    if armed:
        if cleared is not None and not _rewrite_cleared_sticky(gh, pr, tee):
            return "NOT-ARMED a hold landed during the review-done settle; disarmed"
        return "ARMED"
    why = next((ln for ln in reversed(lines) if ln.startswith("arm: ")), "") or \
        (lines[-1] if lines else "arm declined")
    return f"NOT-ARMED {why}"


def _compute_terminal(res: RunResult, armed: bool) -> TerminalState:
    """Resolve terminal state after Phase 7; retry_cap beats armed."""
    if res.retry_cap:
        return TerminalState.SHIPPED_HELD
    if armed:
        return TerminalState.SHIPPED_ARMED
    return TerminalState.SHIPPED_HELD


# --- Phase 2 local-gate remediation ------------------------------------------
# One denial class is mechanical: bin/pre-commit-hook rejecting a commit because a
# touched doc's last_verified was not bumped. In a harness run the agent already made
# that edit as part of implementing a plan and simply omitted the stamp, so bumping it
# is completing the on-touch rule, not certifying unread content. Every other class
# stays fail-closed on exit 3.
_DOC_FIX_SCRIPT = "bin/check-docs"
_DOC_FIX_FLAG = "--fix-dates"
_REMEDIATION_NOTE = "Auto-remediated: bumped last_verified for on-touch docs"


def _doc_gate_base(worktree: str) -> str:
    """The base bin/pre-commit-hook hands to check-docs, derived identically.

    bin/pre-commit-hook:54 --
        doc_base=$(git merge-base HEAD origin/master 2>/dev/null) || doc_base=""
    Deriving it the same way is what makes the fix and the gate read ONE changed set;
    a hardcoded "origin/master" would be a second, independently-drifting base.
    An empty result means the hook skips its doc gate entirely (fetch-less clone), so
    it also means there is nothing here to remediate.
    """
    proc = subprocess.run(["git", "-C", worktree, "merge-base", "HEAD", "origin/master"],
                          capture_output=True, text=True, errors="replace")
    return proc.stdout.strip() if proc.returncode == 0 else ""


def _remediate_doc_staleness(worktree: str, git, log) -> int:
    """Run the on-touch date bump the hook asked for, stage it, return how many docs
    moved. Never raises: returns 0 when nothing changed and -1 when remediation could not run."""
    try:
        base = _doc_gate_base(worktree)
    except OSError as exc:
        log(f"phase2: cannot remediate doc-staleness - git merge-base: {exc}")
        return -1
    if not base:
        log("phase2: cannot remediate doc-staleness - no merge-base with origin/master")
        return -1
    argv = [os.path.join(worktree, _DOC_FIX_SCRIPT), _DOC_FIX_FLAG, f"--since={base}"]
    try:
        proc = subprocess.run(argv, cwd=worktree, capture_output=True,
                              text=True, errors="replace")
    except OSError as exc:
        log(f"phase2: cannot remediate doc-staleness - {_DOC_FIX_SCRIPT}: {exc}")
        return -1
    # A non-zero exit is NOT fatal: --fix-dates still reports findings it cannot fix
    # (a dead reference, a future date). The retried commit is the authority on
    # whether the gate cleared, so count what moved and let the hook decide.
    # run() called git.stage_all() before commit_all (Phase 5.5: commit_all's own
    # `add -A` ran before the hook refused), so the tree was clean against
    # the index; every path --fix-dates rewrote is now an UNSTAGED change. That is an
    # exact count with no parsing of the script's prose.
    try:
        out = subprocess.run(["git", "-C", worktree, "diff", "-z", "--name-only", "--", "*.md"],
                             capture_output=True, text=True, errors="replace").stdout
    except OSError as exc:
        log(f"phase2: cannot remediate doc-staleness - git diff: {exc}")
        return -1
    n = len([p for p in out.split("\0") if p])
    if n == 0:
        log(f"phase2: {_DOC_FIX_SCRIPT} {_DOC_FIX_FLAG} bumped nothing "
            f"(exit {proc.returncode}) - failing closed")
        return 0
    try:
        git.stage_all()
    except Exception as exc:  # noqa: BLE001 - the contract is -1, never a raise
        log(f"phase2: cannot remediate doc-staleness - stage_all: {exc}")
        return -1
    log(f"phase2: auto-remediated doc-staleness - bumped last_verified in {n} docs "
        f"(base: {base[:12]})")
    return n


def _unplanned_candidates(plan, files: list[str], diff_body: str, log) -> list[str]:
    """Pre-pass for pr-copy: the unplanned paths before any `## Declared scope` exists.

    A superset of the final list, since a declared path only clears notes. A scope-check
    hang logs and returns [], so the pre-pass adds no failure mode; the later call in
    _inject_scope_notes keeps its fail-closed timeout.
    """
    try:
        notes = scope_conformance.scope_notes(plan, files, diff_body, "")
    except HarnessError as e:
        log(f"phase2: scope pre-pass skipped ({e.kind})")
        return []
    return [n.split(" ", 2)[1] for n in notes if n.startswith("unplanned ")]


def _pr_copy(llm, git, gh, fixture, slug, cls, plan, log, files=None,
             diff_body="") -> tuple[dict, bool]:
    """Phase 2 commit/PR copy: ({title, commit_subject, summary_md}, degraded).

    Re-run with an open PR and nothing to commit: the Sonnet call is skipped. Its title
    and body would reach neither a commit (commit_all returns "" on a clean index) nor
    the PR (pr_create is skipped when the PR exists). No arming condition reads the title: condition
    (8) holds on changed UI paths and labels (armable.ui_hold). The skip path still returns the live title so a
    later reader of copy["title"] cannot see a chore: title on a feat: PR. summary_md is
    "" there: the live body already carries the runner's Manual Testing section, and
    passing it back would log a false "stripped model-authored" line.

    Unparseable model output ("llm-invalid-output") falls back to the branch's own
    commit subject instead of failing the run, and returns degraded=True so the caller
    holds arming: an unreviewed title is a feat-vs-chore call no model
    made. Any other error kind still propagates.

    The model path returns schemas.coerce_pr_copy(copy, cls), so title, commit_subject and
    type agree and a diff with no GM-visible file (Classification.has_gm_visible False)
    can never open a feat: PR. Phase 2 passes the writer classification from _copy_inputs as
    cls. The degraded path calls schemas.coerce_copy_type on the
    single subject string (the degraded dict has no type key). The skip path is
    deliberately left alone: its title is the live one, and retyping only the dict would
    let a later reader see chore: on a feat: PR.
    """
    if gh.pr_exists() and not git.has_changes_to_commit():
        head_subject = git.branch_head_subject()
        title = gh.pr_title() or head_subject or f"chore: {slug}"
        log("phase2: PR exists and tree is clean — pr-copy skipped")
        return {"title": title, "commit_subject": head_subject or title,
                "summary_md": ""}, False
    if fixture:
        plan_excerpt = (fixture.get("plan_content") or "")[:4000]
    elif plan.found and plan.path:
        with open(plan.path) as fh:
            plan_excerpt = fh.read()[:4000]
    else:
        plan_excerpt = ""
    unplanned_paths = _unplanned_candidates(plan, files, diff_body, log) if files else []
    try:
        copy = llm.call(schemas.PR_COPY_PURPOSE, "sonnet",
                        llm_calls.pr_copy_prompt(slug, cls, plan, plan_excerpt, unplanned_paths=unplanned_paths),
                        schemas.validate_pr_copy,
                        normalizer=schemas.normalize_pr_copy)
        return schemas.coerce_pr_copy(copy, cls), False
    except HarnessError as e:
        if e.kind != "llm-invalid-output":
            raise
        log(f"phase2: pr-copy DEGRADED ({cut_output(e.detail, 200)}) — using commit subject")
    subject = git.branch_head_subject()
    if not re.match(r"^[a-z]+(\([^)]*\))?!?:", subject):
        # No conventional subject to borrow. feat: is the fail-closed type: it trips the
        # human-signoff hold. coerce_copy_type re-types docs/test/non-code diffs and turns
        # feat: into chore: on a tooling-only diff; arming is still held on this path by
        # degraded=True (copy_degraded), so the floor is never the only guard here.
        subject = f"feat: {subject or slug}"
    subject = schemas.coerce_copy_type(subject, cls)
    return {"title": subject, "commit_subject": subject,
            "summary_md": f"## Summary\n- {subject}\n"}, True


def _upsert_no_adr_markers(body: str, plan) -> str:
    """Prepend the plan's no-ADR marker lines to the top of the PR body.
    Plan-blind (plan None / plan.found False) or no markers => passthrough.
    Idempotent: a marker already present anywhere in the body is not re-added."""
    if plan is None or not plan.found:
        return body
    markers = getattr(plan, "no_adr_markers", None) or []
    to_prepend = [m for m in markers if m not in body]
    if not to_prepend:
        return body
    return "\n".join(to_prepend) + "\n\n" + body


# Space-separated issue numbers from `bin/post-plan-now --closes <n>`. The launcher always
# sets it, so an ambient value in the caller's shell never reaches a run.
FIRE_CLOSES_ENV = "POSTPLAN_CLOSES"


def _backlog_issue_lists(plan, log) -> tuple[list[int], list[int]]:
    """(closes, refs) for this PR: the plan's bullets plus the numbers named at fire time.
    A number the plan lists as refs stays open, because closing a partly fixed issue
    loses the rest of its work."""
    issues = plan.backlog_issues if (plan and plan.found) else []
    closes = [n for k, n in issues if k == "closes"]
    refs = [n for k, n in issues if k == "refs"]
    for tok in os.environ.get(FIRE_CLOSES_ENV, "").split():
        if not re.fullmatch(r"[1-9][0-9]*", tok):
            log(f"phase2: WARN ignoring bad {FIRE_CLOSES_ENV} value {tok!r}")
            continue
        n = int(tok)
        if n in refs:
            log(f"phase2: WARN --closes {n} ignored: the plan lists backlog#{n} as refs")
            continue
        if n not in closes:
            closes.append(n)
    return closes, refs


def _apply_backlog_closes(body: str, plan, log) -> str:
    """Normalize closing keywords from the plan's `## Backlog issues` section and
    from `--closes`. Neither source names an issue => passthrough."""
    closes, refs = _backlog_issue_lists(plan, log)
    new = normalize_backlog_closes(body, closes, refs)
    if new != body:
        log(f"phase2: backlog closes normalized (closes={closes} refs={refs})")
    return _apply_tracking_issue(new, plan, log)


# One `<!-- tracking-issue: closes #N -->` or `refs #N` line in the plan names a
# same-repo issue (the nightly docfix stale-docs issue) this PR closes or only
# references. bin/docfix-split writes it into each pile's seeded plan.
_TRACKING_ISSUE_RE = re.compile(r"^<!-- tracking-issue: (closes|refs) #([0-9]+) -->$", re.M)


def _tracking_closing_re(num: str):
    """A closing keyword (optional colon) before a bare same-repo `#num`. The
    lookbehind skips `owner/repo#num`; the lookahead skips `#num0`."""
    return re.compile(
        r"\b(?:close[sd]?|fix(?:es|ed)?|resolve[sd]?):?\s+(?<![\w/-])#"
        + num + r"(?![0-9])", re.I)


def _apply_tracking_issue(body: str, plan, log) -> str:
    """Write `Closes #N` or `Refs #N` from the plan's single tracking-issue marker.
    No plan, an unreadable plan file, or other than exactly one marker => passthrough.
    Idempotent: a second call changes nothing."""
    if plan is None or not plan.found or not plan.path:
        return body
    try:
        with open(plan.path, encoding="utf-8") as fh:
            text = fh.read()
    except OSError:
        return body
    found = _TRACKING_ISSUE_RE.findall(text)
    if len(found) != 1:
        return body
    kind, num = found[0]
    closing = _tracking_closing_re(num)
    if kind == "closes":
        if closing.search(body):
            return body
        new = body.rstrip("\n") + f"\n\nCloses #{num}\n"
    else:
        new = closing.sub(f"Refs #{num}", body)
        if not re.search(r"(?<![\w/-])Refs #" + num + r"(?![0-9])", new):
            new = new.rstrip("\n") + f"\n\nRefs #{num}\n"
    if new != body:
        log(f"phase2: tracking issue #{num} written as {kind}")
    return new


def _check_backlog_closes(gh, pr, plan, log, res=None) -> None:
    """Lever-3 self-check: ask GitHub which issues this PR will close. Logs a loud
    WARN when the closes from the plan or --closes disagree. Asks even when the plan lists none, so a
    plan-blind run still records the answer: on a master-based PR, sets
    res.backlog_closes ("backlog#N, ..." or "none") for the RESULT line and the
    finish DM. Never raises; never blocks arming."""
    try:
        closes, _ = _backlog_issue_lists(plan, log)
        base, refs = gh.pr_closing_refs(pr)
        if closes:
            log(backlog_closes_mismatch(closes, base, refs))
        if base == "master" and res is not None:
            nums = sorted({n for repo, n in refs if repo.lower() == BACKLOG_REPO.lower()})
            res.backlog_closes = ", ".join(f"backlog#{n}" for n in nums) or "none"
            log(f"phase6: backlog closes on merge: {res.backlog_closes}")
    except Exception as e:
        log(f"phase2: backlog-closes self-check skipped ({cut_output(str(e), 120)})")
        return


def _sweep_out_of_scope(gh, pr, plan, slug, log) -> list[int]:
    """File one backlog issue per `## Out of Scope` deferral. Additive: never raises,
    never touches arming state. Dedup lives in outofscope.file_deferral_issues."""
    if not (plan and plan.found and plan.deferral_hits):
        return []
    try:
        hits = [outofscope.DeferralHit(*t) for t in plan.deferral_hits]
        nums = outofscope.file_deferral_issues(
            gh, hits, slug, pr, log=log,
            plan_name=os.path.basename(plan.path) or f"{slug}.md")
        log(f"oos-sweep: {len(hits)} hits, {len(nums)} issues filed")
        return nums
    except Exception as exc:  # broad on purpose: the sweep is never a run failure
        log(f"oos-sweep: sweep failed ({type(exc).__name__}: {exc})")
        return []


def _inject_residual_phases(copy: dict, plan, files: list[str], log) -> list[str]:
    """Phase 2: upsert `## Residual Phases` into copy["summary_md"] from phase-omission items.

    Runs AFTER _mechanical_body_pass so a corrected body cannot drop the block, and BEFORE the
    commit so the commit body and the PR body carry it. Idempotent: an empty item list
    removes a stale block. Never raises on a plan-blind run (phase_omission_items returns
    [] when plan.found is False). Returns the items for the caller's log line. Exemption
    notes (`UNCHECKABLE-PHASE`, `NO-DIFF-PHASE`, `NO-DIFF-IGNORED`) are logged under
    `phase2 residual-phase-exempt:` and never enter the `## Residual Phases` block or the
    return value.
    """
    notes: list[str] = []
    items = conformance.phase_omission_items(plan, files, notes=notes)
    copy["summary_md"] = upsert_residual_phases(copy["summary_md"],
                                                render_residual_phases(items))
    for it in items:
        log(f"phase2 residual-phase: {it}")
    for note in notes:
        log(f"phase2 residual-phase-exempt: {note}")
    return items


def _inject_merge_danger(copy: dict, worktree: str, diff_body: str, log, *,
                         state_dir=None, slug: str = "") -> list[str]:
    """Phase 2: mechanical Merge danger floor; the LLM line in summary_md only supplies Why
    and may raise Door / Blast radius. Always runs, fixture or live, degraded or not.

    Returns the merge-danger findings for the final body ([] when it carries one well-formed
    line). Each finding is logged here and Phase 2 drops the return value: a finding neither
    degrades the run nor holds arming. The hold is condition (18) in harness/armable.py,
    which reads the live PR body at arm time against the master-diff floor.

    An empty summary_md is the clean-tree rerun: the live body is left as is, and condition
    (18) reads that body at arm time."""
    if not copy["summary_md"]:
        return []
    copy["summary_md"] = _merge_danger_body(copy["summary_md"], worktree, diff_body, log, "phase2",
                                            state_dir=state_dir, slug=slug)
    findings = merge_danger.validate_merge_danger_field(copy["summary_md"])
    for f in findings:
        log(f"phase2 finding: {f}")
    return findings


def _phase2_merge_danger_of(summary_md: str):
    """The MergeDanger line Phase 2 injected into `summary_md`, or None when there is none
    (clean-tree rerun: empty summary) or the line is malformed (a real condition (18)
    verdict, never refilled)."""
    try:
        return merge_danger.parse_merge_danger(summary_md) if summary_md else None
    except merge_danger.MalformedMergeDanger:
        return None


def _retry_merge_danger(gh, pr, body: str, phase2_md, worktree, diff_body: str, log, res, *,
                        state_dir=None, slug: str = "") -> str:
    """Phase 6.5: one bounded refill of the Merge danger line this run's Phase 2 wrote.

    Retries only when Phase 2 computed a line this run (phase2_md) and the live body
    classifies MISSING. ONE-WAY, MALFORMED and UNREADABLE are real verdicts and are never
    touched; a run whose Phase 2 wrote nothing (clean-tree rerun) never refills. The line
    re-applied is phase2_md itself, then the raise-only later-phase floor, so the Door can
    only go up. Returns the body condition (18) should classify. Fail closed: any error
    leaves the body as is, and the retry is still recorded so the hold says so."""
    if phase2_md is None or merge_danger.classify_body(body) != "MISSING":
        return body
    res.retries["merge-danger"] = 1
    try:
        refilled = merge_danger.inject_merge_danger(body, phase2_md)
        refilled = _merge_danger_body(refilled, worktree, diff_body, log, "phase6.5",
                                      state_dir=state_dir, slug=slug)
        gh.pr_edit_body(pr, refilled)
        fresh = gh.pr_body_fresh() or ""   # what GitHub holds now, never our own last write
        log("phase6.5: merge-danger line missing from the live body; re-applied the Phase 2 "
            f"line once -> state={merge_danger.classify_body(fresh)}")
        return fresh
    except (HarnessError, OSError, subprocess.SubprocessError, ValueError) as exc:
        log(f"phase6.5: merge-danger refill failed ({exc}); condition (18) holds")
        return body


def _inject_how_to_revert(copy: dict, diff_body: str, log) -> None:
    """Phase 2: advisory How to revert line, placed after Merge danger. Log-only: no finding,
    no degraded body check. An empty summary_md is the clean-tree rerun and is left as is."""
    if not copy["summary_md"]:
        return
    try:
        copy["summary_md"], source = how_to_revert.apply_to_body(copy["summary_md"], diff_body)
    except Exception as exc:  # advisory field: never fail Phase 2 over it
        log(f"phase2: how-to-revert skipped ({exc})")
        return
    log(f"phase2: how-to-revert source={source}")


def _door_owner(phase: str, body: str, round_start_body, state_dir, slug: str, log):
    """(owned, fresh, start_md) for a later phase's Merge danger line.

    owned: the line the PR carried at round start equals the line the harness last saved.
    fresh: owned, and the line in `body` differs from the saved one, so an LLM spoke this round.
    start_md: the parsed round-start line, or None. A saved line that differs from the round-start
    line writes the sticky tombstone. Phase 2, a missing state dir or slug, and any error all
    return not owned (fail closed)."""
    if phase == "phase2" or state_dir is None or not slug:
        return False, False, None
    try:
        try:
            prior = parse_merge_danger(body)
        except merge_danger.MalformedMergeDanger:
            prior = None
        start = body if round_start_body is None else round_start_body
        try:
            start_md = parse_merge_danger(start)
        except merge_danger.MalformedMergeDanger:
            start_md = None
        saved = savedline.load_line(state_dir, slug)
        # the re-rendered line below has round checkbox brackets; an older saved line may not
        saved = saved and plain_brackets(saved)
        owned = saved is not None and start_md is not None and render_merge_danger(start_md) == saved
        if saved is not None and start_md is not None and not owned:
            savedline.mark_human(state_dir, slug)
            log(f"{phase}: Merge danger line edited outside the harness; raise-only from now on")
        fresh = owned and prior is not None and render_merge_danger(prior) != saved
        return owned, fresh, start_md
    except Exception as exc:  # noqa: BLE001 - fail closed: unknown ownership is raise-only
        log(f"{phase}: Merge danger ownership check failed ({exc}); raise-only")
        return False, False, None


def _keep_round_start_raise(prior, start_md):
    """Raise-only against the round-start line: a non-owned round never lowers the Door or
    Blast radius the PR carried when the round began. Returns the line to merge with the floor."""
    if start_md is None or prior is None:
        return prior if prior is not None else start_md
    door_up = _md_rank(start_md.door, merge_danger.DOORS) > _md_rank(prior.door, merge_danger.DOORS)
    blast_up = _md_rank(start_md.blast, merge_danger.BLAST) > _md_rank(prior.blast, merge_danger.BLAST)
    if not (door_up or blast_up or (start_md.self_governing and not prior.self_governing)):
        return prior
    return merge_danger.MergeDanger(
        start_md.door if door_up else prior.door,
        start_md.blast if blast_up else prior.blast,
        start_md.why if door_up else prior.why,
        self_governing=prior.self_governing or start_md.self_governing)


def _md_rank(value: str, scale) -> int:
    return scale.index(value) if value in scale else 0


def _merge_danger_body(body: str, worktree: str, diff_body: str, log, phase: str, *,
                       state_dir: str | None = None, slug: str = "",
                       round_start_body: str | None = None) -> str:
    """Return `body` carrying exactly one Merge danger line: the mechanical floor merged
    with the line in the body.

    Phase 2 writes the line, applies the raise bar to an LLM one-way above the floor, and saves
    the line it wrote. A later phase whose round-start line equals the saved line owns it, so it
    re-judges the newest LLM line with the Phase 2 bar and may lower the Door to the floor. Any
    other later phase is raise-only against both the floor and the round-start line. A round-start
    line that differs from the saved one leaves a tombstone, so the PR stays raise-only for good.
    A later phase leaves a missing or malformed line alone for condition (18) to hold: refilling
    it would turn a deleted one-way line into the mechanical two-way."""
    if phase != "phase2":
        try:
            if merge_danger.parse_merge_danger(body) is None:
                log(f"{phase}: merge-danger line missing, left for condition (18) to hold")
                return body
        except merge_danger.MalformedMergeDanger as exc:
            log(f"{phase}: merge-danger line malformed, left for condition (18) to hold ({exc})")
            return body
    mech = merge_danger.derive_from_worktree(worktree or ".", diff_body)
    try:
        prior = merge_danger.parse_merge_danger(body)
    except merge_danger.MalformedMergeDanger as exc:
        log(f"{phase}: merge-danger line malformed, using mechanical Why ({exc})")
        prior = None
    owned, fresh, start_md = _door_owner(phase, body, round_start_body, state_dir, slug, log)
    if phase != "phase2" and not owned:
        prior = _keep_round_start_raise(prior, start_md)
    final = merge_danger.merge_verdicts(mech, prior.door if prior else None,
                                        prior.blast if prior else None,
                                        prior.why if prior else None,
                                        llm_self_governing=(prior.self_governing if prior else False),
                                        llm_raise_bar=(phase == "phase2" or (owned and fresh)))
    if owned and fresh and start_md.self_governing:
        final = dataclasses.replace(final, self_governing=True)
    if prior and prior.door == "one-way" and final.door == "two-way":
        log(f"{phase}: LLM one-way kept at the mechanical two-way floor; the Why names no "
            f"irreversible effect ({prior.why[:80]!r})")
    log(f"{phase}: merge danger Door={final.door} Blast={final.blast} "
        f"self_governing={final.self_governing} triggers={list(final.triggers)} owned={owned}")
    if state_dir is not None and slug and (phase == "phase2" or owned):
        savedline.save_line(state_dir, slug, render_merge_danger(final))
    return merge_danger.inject_merge_danger(body, final)


def _arm_merge_danger_state(body: str, worktree, diff_body: str, log) -> str:
    """Phase 6.5: condition (18) state for the arm body, re-checked against this diff.

    The body alone cannot show a stripped Self-governing segment or a Door lowered by
    hand, so a TWO-WAY body is re-checked against the mechanical floor. A floor that
    cannot be derived holds (fail closed)."""
    state = merge_danger.classify_body(body)
    if state != "TWO-WAY":
        return state
    try:
        floor = merge_danger.derive_from_worktree(worktree or ".", diff_body)
    except Exception as exc:  # fail closed: an unreadable floor holds condition (18)
        log(f"phase6.5: merge-danger floor unreadable ({exc}); condition (18) holds")
        return "UNREADABLE"  # derive failed: hold
    return merge_danger.classify_with_floor(body, floor)


def _review_base(git, log=None, label="slim-review"):
    """The review base for reviewer-facing diffs (LiveGit.review_base). A git double that
    lacks the method reviews the master diff, as every run did before stacked-PR review existed."""
    fn = getattr(git, "review_base", None)
    rb = fn() if callable(fn) else MASTER_REVIEW_BASE
    if log is not None:
        log(f"{label}: review base: {rb.describe()}")
    return rb


def _copy_inputs(git, cls, files, diff, log):
    """Phase 2 writer inputs (backlog#2386, #2537): (base, cls, files, diff) for the PR
    copy, the commit message, the body-count pass, scope notes and how-to-revert. A
    stacked branch gets the diff against its declared parent (LiveGit.copy_base). An
    unstacked branch, a double without copy_base, an empty parent-scoped diff or a git
    error gets the master objects back unchanged. res.classification, merge-danger and
    every arming input keep the master diff."""
    refresh = getattr(git, "refresh_copy_parent", None)
    if callable(refresh):
        try:
            refresh()
        except (HarnessError, OSError) as e:
            log(f"phase2: parent refresh failed ({e}); pr-copy base uses the local origin refs")
    try:
        fn = getattr(git, "copy_base", None)
        rb = fn() if callable(fn) else MASTER_REVIEW_BASE
        if rb == MASTER_REVIEW_BASE:
            return rb, cls, files, diff
        cdiff = git.diff_vs_base(rb.ref)
        if not cdiff.strip():
            log(f"phase2: pr-copy base {rb.describe()} has an empty diff; writer keeps the master diff")
            return MASTER_REVIEW_BASE, cls, files, diff
        cfiles = git.changed_files(rb.ref)
        ccls = classify(cfiles, cdiff, git.modified_files(rb.ref))
    except (HarnessError, OSError) as e:
        log(f"phase2: pr-copy base failed ({e}); writer keeps the master diff")
        return MASTER_REVIEW_BASE, cls, files, diff
    log(f"phase2: pr-copy base: {rb.describe()} ({len(cfiles)} of {len(files)} files)")
    return rb, ccls, cfiles, cdiff


def _landed_later_review_inputs(git, rbase, log):
    """Review-base inputs for the planned-landed arming filter, or None on the master base.

    The Phase 5.5 reviewer judged the diff against ``rbase``. A file only the parent
    changed must not clear the reviewer's MISSING item. A git failure returns empty
    inputs, which keeps every planned-landed hold."""
    if rbase is None or rbase.parent is None:
        return None
    try:
        return git.conformance_files(rbase.ref), git.diff_vs_base(rbase.ref)
    except Exception as exc:  # noqa: BLE001
        log(f"arming: review-base landed-later inputs unreadable ({exc}); keeping planned-landed holds")
        return (), ""  # fail closed: empty review-base inputs keep every hold


def _inject_scope_notes(copy: dict, plan, files: list[str], diff_body: str, pr_body: str,
                        log) -> list[str]:
    """Phase 2: upsert `## Unplanned changes` into copy["summary_md"] from scope notes.

    Runs right after _inject_residual_phases. Advisory only: no hold. The one
    fail-closed path is a scope-check hang, which raises HarnessError(subprocess-timeout)
    out of scope_notes. `pr_body` is the body being authored, so a `## Declared scope` or
    `## Plan gaps` section in it clears its own note; the helper strips generated
    marker spans first, so this block never declares itself. Idempotent: an empty note
    list removes a stale block. Returns the notes for the caller's log line. A pr-copy
    `## Unplanned change reasons` section is removed from the body and each reason is
    inlined on its path's bullet; the helper ignores that section, so a reason never clears a note.
    """
    notes = scope_conformance.scope_notes(plan, files, diff_body, pr_body)
    reasons, copy["summary_md"] = extract_scope_reasons(copy["summary_md"])
    block = render_scope_notes(notes, numstat=numstat_counts(diff_body), reasons=reasons,
                               changed_count=len(files))
    copy["summary_md"] = upsert_scope_notes(copy["summary_md"], block)
    for n in notes:
        log(f"phase2 scope-note: {n}")
    return notes


def _mechanical_body_pass(git, gh, copy, copy_degraded, log, worktree=None, diff=None) -> dict:
    """Phase 2 mechanical body pass: {corrected_body, findings}, or {} when skipped.

    No model call. Skips when pr-copy was degraded (the fallback body is a one-line
    stub with nothing to reconcile) or when the subject text resolves to empty. On the
    clean-tree rerun summary_md is '' and the subject is the live PR body, read through
    gh.pr_body_fresh() so a body edited on GitHub is what gets checked. Order is fixed:
    body_numbers.correct_body_numbers first, body_numbers.annotate_test_count_mismatches
    second, so the test-count note sits on the corrected text.
    diff, when given, is the writer's diff (Phase 2 on a stacked branch); every other
    caller reads git.diff_vs_base().
    """
    if copy_degraded:
        log("phase2: body pass skipped (pr-copy degraded)")
        return {}

    diff = git.diff_vs_base() if diff is None else diff
    ns = name_status_text(diff)
    nums = numstat_text(diff)

    if copy["summary_md"]:
        subject = copy["summary_md"]
    else:
        subject = gh.pr_body_fresh() or ""
    if not subject:
        log("phase2: body pass skipped (empty body)")
        return {}

    corrected = body_numbers.correct_body_numbers(subject, ns, nums)
    if corrected != subject:
        log("phase2: body pass corrected numbers mechanically")

    read_file = (None if worktree is None
                 else (lambda p: body_numbers.read_worktree_file(worktree, p)))
    annotated, tc_findings = body_numbers.annotate_test_count_mismatches(
        corrected, diff, read_file)
    for f in tc_findings:
        log(f"phase2 finding: {f}")
    return {"corrected_body": annotated, "findings": list(tc_findings)}


def _post_fix_meta_checks(worktree, pr, flag, *, live, fixture, log) -> int:
    """Phase 7: post-pr meta-checks on the head the fix loop left behind.

    rc 0 is the only result that deletes the pre-push flag. rc 1 (red) and rc 2
    (could not run / UNKNOWN) leave it in place: condition (16) clears on fresh
    evidence only, never on a failure to gather it.
    """
    if live and pr:
        argv = [os.path.join(worktree or "", "bin", "run-meta-checks-local"),
                "--stage", "post-pr", "--pr", str(pr)]
        try:
            rc = subprocess.run(argv, cwd=worktree, capture_output=True, text=True).returncode
        except OSError:
            rc = 2
    else:
        # replay-only seam, the meta_checks_post_rc pattern. Absent key = 2 (UNKNOWN), so
        # a legacy fixture that scripts a green fix loop can never clear (16) by omission.
        rc = int((fixture or {}).get("meta_checks_post_rc_after_fix", 2))
    if rc == 0:
        try:
            os.unlink(flag)
            log("phase7 re-arm: post-pr meta-checks passed on current head; pre-push flag deleted")
        except FileNotFoundError:
            log("phase7 re-arm: post-pr meta-checks passed on current head; no pre-push flag present")
    else:
        log(f"phase7 re-arm: post-pr meta-checks rc={rc} on current head; pre-push flag kept")
    return rc


def run_meta_checks_local(git, repo_root, base, log, *, body_file=None, live=True,
                         failures_out: list | None = None, llm=None) -> bool:
    if os.environ.get("PRE_PUSH_META_CHECKS_SKIP") == "1":
        log("phase2: meta-checks SKIPPED (PRE_PUSH_META_CHECKS_SKIP=1)")
        return True
    calls = getattr(git, "meta_checks_calls", None)
    if calls is not None:
        calls.append(("pre-push", git.pushes if hasattr(git, "pushes") else -1))
    if not live:
        return True
    if not repo_root:
        # No worktree path to run the gate from. Without this guard subprocess.run
        # raises FileNotFoundError out of chdir(""), aborting Phase 2 before the push.
        log("phase2: meta-checks SKIPPED (no worktree path)")
        return True
    runner = os.path.join(repo_root, "bin", "run-meta-checks-local")
    argv = [runner, "--stage", "pre-push", "--base", base]
    if body_file:
        argv += ["--body-file", body_file]
    flag = meta_checks_flag_path(git.branch(), META_CHECKS_TMP_DIR)
    result = subprocess.run(argv, cwd=repo_root, capture_output=True, text=True)
    last_result = result
    rc = result.returncode
    if rc == 3:
        raise HarnessError("local-gate",
                           f"meta-checks filter-parse failure: {cut_output((result.stderr or '').strip(), 200)}",
                           cmd=" ".join(argv), output=(result.stderr or ""))
    if rc == 0:
        try:
            os.unlink(flag)
        except FileNotFoundError:
            pass
        return True
    # rc == 1: one bounded fix attempt
    # os.path.exists (not isdir) because .git is a regular file in bin/wt-new worktrees
    worktree = repo_root if os.path.exists(os.path.join(repo_root, ".git")) else None
    if worktree and _remediate_doc_staleness(worktree, git, log) > 0:
        git.commit_all(f"{_DOC_STALENESS_SUBJECT}\n\n{_REMEDIATION_NOTE}")
        result2 = subprocess.run(argv, cwd=repo_root, capture_output=True, text=True)
        last_result = result2
        rc2 = result2.returncode
        if rc2 == 3:
            raise HarnessError("local-gate",
                               f"meta-checks filter-parse failure: {cut_output((result2.stderr or '').strip(), 200)}",
                               cmd=" ".join(argv), output=(result2.stderr or ""))
        if rc2 == 0:
            try:
                os.unlink(flag)
            except FileNotFoundError:
                pass
            return True
    # One bounded prose-fix pass (harness/prosefix.py) when check-prose-since is the
    # only failing gate. On failure it resets to its own head_before, so the flag,
    # log line, and pushed tree below are exactly what they would have been.
    if (llm is not None and worktree
            and prosefix.failed_check_names(last_result.stdout or "")
            == [prosefix.PROSE_CHECK]):
        if prosefix.attempt_prose_fix(
                git=git, llm=llm, repo=worktree, argv=argv,
                first_stdout=last_result.stdout or "",
                commit=lambda m: _commit_with_gate_remediation(git, worktree, m, log),
                log=log):
            try:
                os.unlink(flag)
            except FileNotFoundError:
                pass
            return True
    # Still failing: write flag file and push anyway
    output = (last_result.stdout or "").strip()
    names = [line.split("META-CHECK-FAILED:", 1)[1].strip()
             for line in output.splitlines()
             if line.startswith("META-CHECK-FAILED:")]
    failed_names = " ".join(names) or "unknown"
    if failures_out is not None:
        # bin/run-meta-checks-local prints one interleaved stream, so every failing
        # name carries the same tail excerpt -- the same thing a human reads.
        excerpt = cut_output(output, META_CHECK_OUTPUT_CAP, tail=True)
        failures_out.extend({"name": n, "output": excerpt} for n in (names or ["unknown"]))
    try:
        with open(flag, "w") as fh:
            fh.write(failed_names + "\n")
    except OSError:
        pass
    log(f"phase2: META-CHECKS FAILED ({failed_names}) — pushing anyway, auto-merge will not arm")
    return False


_GATE_FIX_NOTE = ("Local gate auto-fix: tools/postplan-harness/harness/gatefix.py edited "
                  "the tree after a local gate denial; see the PR body gate-fix block.")


def _gate_retry_ready(e, attempt, *, git, gh, pr, raw_before_round, head_before, log,
                      round_num) -> bool:
    """True when a Phase 5.5 round may re-run its fixer once after a commit-time
    local-gate denial: a retry is left, the hook class is one a re-edit can clear,
    and _reset_for_gate_retry put the tree and the PR body back."""
    if e.kind != "local-gate" or attempt >= _MAX_ROUND_RETRIES:
        return False
    if classify_local_gate_denial(e.detail or "") in _NO_RETRY_GATE_CLASSES:
        return False
    return _reset_for_gate_retry(git, gh, pr, raw_before_round, head_before, log,
                                 round_num)


def _reset_for_gate_retry(git, gh, pr, raw_before_round, head_before, log,
                          round_num) -> bool:
    """Restore the worktree and the PR body to their pre-round state after a
    refused commit. True only when HEAD never moved, the fixer's paths are
    restored and the tree is clean, and the body is back to the pre-round copy.
    False keeps the existing fail-closed terminal path."""
    try:
        if git.head() != head_before:  # a landed commit is never rolled back here
            return False
        dirty = git.dirty_paths()
        if dirty:
            git.restore_paths(dirty)
        if git.dirty_paths() or git.is_dirty():
            log(f"phase5.5 round {round_num}: tree still dirty after the "
                "local-gate reset - no retry")
            return False
    except Exception:  # noqa: BLE001 - any doubt keeps the fail-closed path
        return False
    if not raw_before_round:  # no pre-round snapshot: the body cannot be proven restored
        return False
    live = gh.pr_body_fresh()
    if not live:  # unreadable body: keep the fail-closed path
        return False
    if live != raw_before_round:
        gh.pr_edit_body(pr, raw_before_round)
        log(f"phase5.5 round {round_num}: restored the pre-round PR body "
            "for the local-gate retry")
    return True


def _attempt_gate_fix(e, *, llm, worktree, res, log, phase):
    """One headless fixer attempt for a local-gate denial, or None when ineligible.

    Once per run: a non-empty res.gate_fix means this run already spent its attempt.
    The ADR path owns its class: an `adr` denial after res.adr_drafted is skipped, so
    the drafter and the fixer never both act on one denial.
    """
    if e.kind != "local-gate":
        return None
    reason = None
    if not worktree:
        reason = "no worktree (replay mode)"
    elif llm is None or res is None:
        reason = "call site not wired"
    elif getattr(res, "gate_fix", None):
        reason = f"already attempted this run ({res.gate_fix.get('status')})"
    elif (classify_local_gate_denial(e.detail or "") == "adr"
          and getattr(res, "adr_drafted", False)):
        reason = "adr denial after this run's ADR draft"
    if reason:
        log(f"{phase}: gatefix skipped: {reason}")
        return None
    log(f"{phase}: local-gate denial at {e.cmd or 'git'} - running one headless "
        f"gate fixer (model={gatefix.GATEFIX_MODEL})")
    return gatefix.attempt_gate_fix(llm, worktree, gate_text=e.full_output or e.detail or "",
                                    failed_cmd=e.cmd or "git", log=log)


def _head_sha(worktree) -> str:
    try:
        return subprocess.run(["git", "-C", str(worktree), "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=30, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _commit_with_gate_fix(git, worktree, message, log, *args, ledger: bool = False, **kwargs):
    """Commit through the gate-fix path.

    `ledger` marked post-plan's own fix commits for the retired approval carry. It is
    accepted and ignored so the call sites stay unchanged.
    """
    del ledger
    return _commit_with_gate_fix_unrecorded(git, worktree, message, log, *args, **kwargs)


def _commit_with_gate_fix_unrecorded(git, worktree, message, log, phase="phase2", *, llm=None,
                                     res=None) -> str:
    """Commit-site gate fixer, outermost: same-commit fix, then ONE plain retry."""
    try:
        # Same call shape the unwrapped sites used: phase is passed only when non-default.
        return (_commit_with_gate_remediation(git, worktree, message, log)
                if phase == "phase2" else
                _commit_with_gate_remediation(git, worktree, message, log, phase=phase))
    except HarnessError as e:
        outcome = _attempt_gate_fix(e, llm=llm, worktree=worktree, res=res, log=log,
                                    phase=phase)
        if outcome is None:
            raise
        if outcome.status != "fixed":
            res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="not-run")
            log(f"{phase}: gate fixer {outcome.status} - failing closed")
            raise
        # This retry keeps the caller's subject, which _AGENT_SUBJECT may not match.
        config = sorted(set(outcome.files) & set(secret_scan.SCAN_CONFIG_FILES))
        if config:
            res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="not-run")
            raise HarnessError("secret-scan",
                               f"{phase}: the gate fixer changed the secret-scan config "
                               f"({', '.join(config)}). Revert that edit before you re-run")
        try:
            retried = git.commit_all(f"{message}\n\n{_GATE_FIX_NOTE}")
        except HarnessError as e2:
            res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="denied")
            if e2.kind == "local-gate":
                log(f"{phase}: hook still denied after the gate fix "
                    f"(class={classify_local_gate_denial(e2.detail or '')}); fixer "
                    f"edits stay in the tree ({', '.join(outcome.files)}) - failing closed")
                raise e from None
            raise
        res.gate_fix = gatefix.record_of(outcome, phase=phase, retry="passed")
        log(f"{phase}: gate fix retry passed sha={retried[:12]}")
        return retried


def _commit_with_gate_remediation(git, worktree: str | None, message: str, log,
                                  phase: str = "phase2") -> str:
    """Phase 2 commit with ONE bounded auto-remediation of the mechanical gate class.

    Only "doc-staleness" is remediable. "byte-budget" (bin/check-rules-byte-budget has
    no --fix flag; trimming prose is human judgment), "adr", and "unknown" all re-raise
    unchanged and land on exit 3 via _FAIL_CLOSED_KINDS.

    Bounded at exactly one retry: a second local-gate denial re-raises the ORIGINAL
    error, so res.error names the gate that actually blocked and nothing loops.

    ADR denials are structurally outside this wrapper -- bin/pre-push-adr-hook is a
    PUSH hook and run() calls git.push() well after commit_all(). The "adr" arm here is
    defence in depth against a locally-installed pre-commit variant, not the protection.

    Phase 5.5 remediation commits through here too, with phase="phase5.5" so its log
    lines don't read as Phase 2's.
    """
    if phase != "phase2":
        _log = log
        log = lambda m: _log(m.replace("phase2:", f"{phase}:", 1))  # noqa: E731
    try:
        return git.commit_all(message)
    except HarnessError as e:
        if e.kind != "local-gate":
            raise
        gate_class = classify_local_gate_denial(e.detail or "")
        log(f"phase2: local-gate denial classified as {gate_class}")
        # Guard on worktree, never on `live`: isolated mode builds a real LiveGit with
        # real commits while live is False, and that is the mode this path is
        # exercised end-to-end in. Replay mode passes worktree=None.
        if gate_class != "doc-staleness" or not worktree:
            raise
        if _remediate_doc_staleness(worktree, git, log) <= 0:
            raise
        try:
            return git.commit_all(f"{message}\n\n{_REMEDIATION_NOTE}")
        except HarnessError as e2:
            if e2.kind != "local-gate":
                raise
            log("phase2: doc-staleness remediation did not clear the gate "
                f"(retry denial: {cut_output(e2.detail, 200)}) - failing closed")
            raise e from None


def _master_sha(worktree: str | None) -> str:
    if not worktree:
        return "origin/master"
    proc = subprocess.run(["git", "-C", worktree, "rev-parse", "origin/master"],
                          capture_output=True, text=True)
    return proc.stdout.strip() or "origin/master"


def _conflict_key(branch: str) -> str:
    return (branch or "").translate(str.maketrans("/:", "--"))


def _conflict_report_section(git, repo: str, prior_body: str | None) -> str:
    try:
        return conflict_report.section_for(
            git.branch(), repo, prior_body=prior_body,
            flag_state=getattr(git, "last_conflict_flag_state", "") or "")
    except Exception:  # conflict report never changes verdict or exit code
        return f"{conflict_report.SECTION_BEGIN}\n{conflict_report.FAILURE_LINE}\n{conflict_report.SECTION_END}"


_FIRED_BY_RE = re.compile(r"[a-z][a-z0-9-]{0,39}")


def _fired_by() -> str:
    """Caller label from POSTPLAN_FIRED_BY, or "unknown". Attribution only: the value
    never reaches a decision, so any unset, empty, or malformed value is "unknown"."""
    v = os.environ.get("POSTPLAN_FIRED_BY", "")
    return v if _FIRED_BY_RE.fullmatch(v) else "unknown"


def _plan_hash(plan) -> str:
    """sha256 of the plan file's BYTES, or "" when there is no readable plan.

    Bytes, not decoded text: reading in text mode applies universal-newline
    translation, so a CRLF plan would hash differently from its own content and a
    carry-forward would be declined for a plan nobody edited. "" is the plan-blind
    value and always declines carry-forward.
    """
    if not getattr(plan, "found", False) or not getattr(plan, "path", ""):
        return ""
    try:
        with open(plan.path, "rb") as fh:
            return hashlib.sha256(fh.read()).hexdigest()
    except OSError:
        return ""


def _stray_master_merges(git, log) -> tuple[str, list[str]]:
    """(base, stray merge SHAs) for the Phase 5.5 history-shape stop. A base that no
    longer resolves yields no stop: Phase 2 already resolved it, and raising here would
    turn a held run into exit 3."""
    try:
        base = _merge_target(git)
    except HarnessError as e:
        log(f"phase5.5: history-shape check skipped ({e.kind})")
        return "origin/master", []
    return base, history_shape.stray_master_merges(getattr(git, "worktree", "") or "", base)


def _conformance_items_pre_verify(plan, conf_files, diff, gh, meta, git) -> list[str]:
    """Condition-(3) items as Phase 5.0 would see them, minus UNMET-CONTRACT (unknowable before verify)."""
    items = conformance.check(plan, conf_files, diff, phase5_status=None, resolutions={},
                              pr_body=gh.pr_body() or meta.get("body", ""),
                              read_file=git.read_worktree_file)
    return [i for i in items if not i.startswith("UNMET-CONTRACT:")]


def _write_conformance_handoff(out_dir: str, unresolved: list[str]) -> None:
    """Publish the Phase 5.0 verdict into the run dir.

    The marker's EXISTENCE is the signal that Phase 5.0 reached its end; the
    bridge carries the items. The bridge is written unconditionally and is
    EMPTY (zero bytes) when clean, because /post-plan Phase 6.5 condition (3)
    tests it with `[ -s "$BRIDGE" ]` — a single stray newline there reads as
    "unresolved items exist" and reproduces the exact spurious hold this
    mechanism exists to remove. Build the payload per-item, never with
    "\\n".join(...) + "\\n".
    """
    open(os.path.join(out_dir, CONFORMANCE_DONE_NAME), "w").close()
    with open(os.path.join(out_dir, CONFORMANCE_BRIDGE_NAME), "w") as fh:
        fh.write("".join(f"{item}\n" for item in unresolved))


def _phase11_cleanup(llm, log) -> None:
    """Phase 11: remove the harness's own scratch. Never raises; never kills by pattern."""
    close = getattr(llm, "close", None)
    if close is None:
        log("phase11: no adapter scratch to remove")
        return
    try:
        close()
        log("phase11: LLM adapter temp cwd removed")
    except Exception as e:  # cleanup must never change the terminal state
        log(f"phase11: cleanup error ignored: {e!r}")


def _state_dir(out_dir: str, live: bool, override) -> str:
    """Return the directory in which per-slug state files are written.

    live runs use the harness's own out/state because bin/post-plan-now pins
    HARNESS to the main checkout, so every worktree's live run shares one record
    per slug; every other run writes under its own out_dir so a test or dry run
    can never overwrite a real PR's record.
    """
    if override is not None:
        return override
    if live:
        return os.path.join(os.path.dirname(os.path.abspath(__file__)), "out", "state")
    return os.path.join(out_dir, "state")


def _finish(res: RunResult, out_dir: str) -> RunResult:
    if res.ledger:
        res.ledger.finished_at = time.time()
    stored = dataclasses.replace(
        res,
        error=_redact(res.error) if res.error else res.error,
        audit=[_redact(ln) for ln in res.audit],
    )
    with open(os.path.join(out_dir, "result.json"), "w") as fh:
        fh.write(stored.to_json())
    with open(os.path.join(out_dir, "audit.log"), "w") as fh:
        fh.write("\n".join(stored.audit) + "\n")
    return res


# Deterministic walls a full skill re-run cannot climb — see exit_code_for. A
# subprocess-timeout is one too: the skill re-run would hang on the same step.
_FAIL_CLOSED_KINDS = ("rebase-conflict", "local-gate", *gitutil.REMOTE_HEAD_KINDS,
                      "llm-usage-limit", "llm-auth-expired",
                      "usage-pause-unconfirmed", "usage-pause-dirty", "base-resolve",
                      "secret-scan", SUBPROCESS_TIMEOUT, PRECOMMIT_HANG)
PAUSE_EXIT = 75   # ADR-0143 reserved pause exit; only with an S marker on disk
REMOTE_UNREACHABLE_EXIT = 76   # remote-unreachable: GitHub unreachable; no skill fallback

# Per-class remedy for a local-gate denial. Every arm is still exit 3 -- naming the
# class only shortens the human's search, it never changes the verdict. "doc-staleness"
# reaching verdict_line at all means the one bounded auto-remediation already ran and
# the gate still said no.
_GATE_REMEDY = {
    "stale-base": ("origin/master moved and the bounded refetch + re-rebase did not catch "
                   "up: run `git fetch origin master && git rebase origin/master`, then "
                   "re-run bin/post-plan-now."),
    "adr": ("The harness's one ADR draft attempt did not clear the hook: write or fix "
            "the ADR for the decision-trigger surface by hand, then re-run "
            "bin/post-plan-now."),
    "byte-budget": ("The .claude/rules byte budget is over cap and check-rules-byte-budget "
                    "has no --fix flag: trim a rule (or move detail into a path-scoped "
                    "*-detail.md companion), then re-run bin/post-plan-now."),
    "doc-staleness": ("Auto-remediation ran and the gate still denied the commit: bump "
                      "last_verified by hand, then re-run bin/post-plan-now."),
    "unknown": "Clear the gate then re-run bin/post-plan-now.",
}
# "byte-budget" above covers a rule over its cap. These two cover a capped skill file.
_SKILL_CAP_REMEDY = ("A skill file is over its byte cap and check-rules-byte-budget has no "
                     "--fix flag: cut old or duplicated wording in that skill file, then "
                     "re-run bin/post-plan-now.")
_RULE_AND_SKILL_CAP_REMEDY = (
    "A rule and a skill file are both over their byte caps and check-rules-byte-budget has "
    "no --fix flag: trim the rule (or move detail into a path-scoped *-detail.md companion) "
    "and cut old or duplicated wording in the skill file, then re-run bin/post-plan-now.")

# One row per kind of byte-budget failure: (start of bin/pre-commit-hook's guidance line,
# action for the RESULT: line, block "Why" sentence, block "Fix" step).
_BUDGET_KINDS = {
    "rule": (
        RULE_OVER_MARKER,
        "trim the rule (or move detail into a path-scoped *-detail.md companion)",
        "A rule file under .claude/rules is over its size limit.",
        "Trim the rule file(s) above, or move detail into a *-detail.md file next to it"),
    "skill": (
        SKILL_OVER_MARKER,
        "cut old or duplicated wording in the skill file",
        "A skill file is over its size limit.",
        "Cut old or duplicated wording in the skill file above"),
    "dead-glob": (
        DEAD_GLOB_MARKER,
        "fix or remove each dead paths: glob so it matches a tracked file",
        "A rule's paths: glob matches no tracked file.",
        "Fix or remove each dead paths: glob that bin/check-rules-byte-budget lists"),
    "uncovered": (
        UNCOVERED_FILE_MARKER,
        "add each changed file a rule newly names to that rule's paths:, or end the line "
        "with <!-- paths-ok: <reason, 15+ characters> -->",
        "A rule names a file this change edits, but none of the rule's paths: globs match it.",
        "Add each file that bin/check-rules-byte-budget lists (or its directory) to that "
        "rule's paths:, or end the line that names it with "
        "<!-- paths-ok: <reason, 15+ characters> -->"),
    "stub": (
        STUB_POINTER_MARKER,
        "restore each missing stub pointer in its always-on file",
        "An always-on rule no longer names a path-scoped rule it has to point to.",
        "Name each unreachable file that bin/check-rules-byte-budget lists in the body of "
        "the always-on file listed with it. If that always-on file was removed, use another "
        "one and update the STUB_REFS rows in that script"),
    "unlisted": (
        UNLISTED_RULE_MARKER,
        "add a paths: key to each unlisted rule, or add it to ALLOWLIST in "
        "bin/check-rules-byte-budget with a reason",
        "An always-loaded rule is not on the allowlist.",
        "Add a paths: key to each rule that bin/check-rules-byte-budget lists as not in the "
        "allowlist, or add it to ALLOWLIST in that script with a reason"),
    "missing": (
        MISSING_RULE_MARKER,
        "restore each missing allowlisted rule with no paths: key, or remove it from "
        "ALLOWLIST in bin/check-rules-byte-budget with a reason and update its STUB_REFS rows",
        "An allowlisted rule is missing or now has a paths: key.",
        "Restore each rule that bin/check-rules-byte-budget lists as missing, with no paths: "
        "key, or remove it from ALLOWLIST in that script with a reason and point its "
        "STUB_REFS rows at another always-on file"),
}


def _gate_text(res: RunResult) -> str:
    """Both kept slices of a hook denial: the 800-char head and the 4000-char tail."""
    return f"{res.error or ''}\n{res.error_output_tail or ''}"


def _budget_kinds(res: RunResult) -> list[str]:
    """_BUDGET_KINDS keys whose guidance line the hook printed, defaulting to an over-cap
    rule. The hook echoes those lines last, so the tail always holds them."""
    text = _gate_text(res)
    return [kind for kind, row in _BUDGET_KINDS.items() if row[0] in text] or ["rule"]


def _gate_remedy(res: RunResult, gate_class: str) -> str:
    """_GATE_REMEDY for the class, with the byte-budget arm naming the action per failure."""
    if gate_class != "byte-budget":
        return _GATE_REMEDY[gate_class]
    kinds = _budget_kinds(res)
    if kinds == ["rule"]:
        return _GATE_REMEDY[gate_class]
    if kinds == ["skill"]:
        return _SKILL_CAP_REMEDY
    if kinds == ["rule", "skill"]:
        return _RULE_AND_SKILL_CAP_REMEDY
    actions = "; ".join(_BUDGET_KINDS[k][1] for k in kinds)
    return (f"check-rules-byte-budget failed and has no --fix flag: {actions}; "
            "then re-run bin/post-plan-now.")


def _reported_gate_class(res: RunResult) -> str:
    """Gate class for REPORTING (verdict_line, human_block). Never use it to branch on remediation.

    `res.error` is `"local-gate: " + detail[:800]`, so a long byte-budget denial loses the
    hook's trailing `Trim the ... above` line and classifies `unknown`. `error_output_tail`
    keeps the last 4000 chars. Upgrade ONLY `unknown` -> `byte-budget`: its remedy text
    claims no action the run took. The other remedies (doc-staleness, adr, stale-base) say
    "Auto-remediation ran" or "the harness's one ADR draft attempt", which is false when
    truncation hid the class from the behavior sites, so they are never upgraded here."""
    head = classify_local_gate_denial(res.error or "")
    if head == "unknown" and classify_local_gate_denial(res.error_output_tail or "") == "byte-budget":
        return "byte-budget"
    return head


def exit_code_for(res: RunResult) -> int:
    """Process exit code from a terminal RunResult.
    3 = fail-closed sentinel: bin/post-plan-now MUST NOT escalate to the /post-plan
        skill session. Seven kinds land here. `rebase-conflict` — a stacked-branch
        rebase a human must judge. `local-gate` — a pre-commit/pre-push hook denial
        (ADR trigger, stale doc, rules byte budget). `remote-head-diverged`: the PR
        branch was rewritten on GitHub with content the harness did not produce; a
        skill re-run would re-rebase and push over it. `uncommitted-edits`: the sync to a
        moved PR branch was refused to protect work in the worktree. `sync-failed`: git
        could not compare the folder with the moved branch, or could not make that update
        for another reason. `llm-usage-limit`: the Claude
        CLI returned a session/rate/API limit message; a skill re-run would hit the
        same wall immediately. `llm-auth-expired`: the Claude CLI login expired; the
        skill re-run uses the same login. All seven are deterministic walls the ~1M-token skill
        re-run cannot climb.
    1 = any other typed failure: bin/post-plan-now re-runs the full /post-plan skill.
    0 = shipped (armed or held), nothing to ship, degraded, hold-repeat declined,
        or rebased-held (rebase-only mode pushed or found nothing to push).
    76 = remote-unreachable: git fetch/push/ls-remote or the base lookup could not reach
        GitHub (publickey, DNS, timeout, 5xx). bin/post-plan-now skips the skill
        fallback; bin/automouse/run refunds the attempt and keeps the plan queued.
    There is no 4: the harness owns Phase 5.5, and the launcher has no resume arm.
    usage-pause maps to 75; main() downgrades it to 3 when the marker is gone."""
    if res.terminal == TerminalState.FAILED and res.error_kind == "usage-pause":
        return PAUSE_EXIT
    if res.terminal == TerminalState.FAILED and res.error_kind == "remote-unreachable":
        return REMOTE_UNREACHABLE_EXIT
    if res.terminal == TerminalState.FAILED and res.error_kind in _FAIL_CLOSED_KINDS:
        return 3
    if res.terminal == TerminalState.DEGRADED:
        return 0          # PR open and held by (9); a skill re-run would re-review a PR a human must judge
    return 0 if res.terminal != TerminalState.FAILED else 1


def _pull_url_base(worktree: str | None) -> str:
    """`https://github.com/<owner>/<repo>/pull` for this worktree's origin, or "".

    Best-effort and never fatal: the verdict line degrades to a bare `PR #<n>`
    when origin is missing or shaped unexpectedly."""
    if not worktree:
        return ""
    try:
        url = subprocess.run(["git", "-C", worktree, "remote", "get-url", "origin"],
                             capture_output=True, text=True, timeout=10).stdout.strip()
    except Exception:
        return ""
    if url.endswith(".git"):
        url = url[:-4]
    # scp-style (git@github.com:o/r), ssh:// (this repo's actual origin), git://, https://
    m = re.match(r"^(?:git@github\.com:|(?:ssh|git|https)://(?:git@)?github\.com/)"
                 r"([^/]+/[^/]+)$", url)
    if not m:
        return ""
    return f"https://github.com/{m.group(1)}/pull"


_BLOCK_BUDGET = 1800          # bin/discord-dm cuts at 1900; the deferred DM adds a ~55-char prefix
_BLOCK_MAX_PATHS = 5
_BLOCK_MAX_PATH_LEN = 120

_TAIL_LINES = 3
_TAIL_LINE_LEN = 160
_TAIL_MAX = 300
_CMD_MAX = 160

_STAGE_RE = re.compile(r"\b(phase\d+(?:\.\d+)?[a-z]?|rebase-only)\b")


_redact = public_cut.redact


def _error_tail(text: str | None) -> list[str]:
    """Last few non-empty lines of `text`, masked and bounded. Hooks and git print
    the deciding line last, so the tail (not the head) is what a reader needs.
    The mask reads the whole text first: a cut or joined line can hide a secret from it."""
    lines = [" ".join(ln.split()) for ln in public_cut.mask(text).splitlines()]
    lines = [ln for ln in lines if ln][-_TAIL_LINES:]
    lines = [ln if len(ln) <= _TAIL_LINE_LEN else "…" + ln[-(_TAIL_LINE_LEN - 1):]
             for ln in lines]
    while len(" ".join(lines)) > _TAIL_MAX and len(lines) > 1:
        lines.pop(0)
    if lines and len(lines[0]) > _TAIL_MAX:
        lines[0] = "…" + lines[0][-(_TAIL_MAX - 1):]
    return lines


def _cmd_text(cmd: str | None) -> str:
    """Masked, flattened command, cut to its head (the subcommand comes first)."""
    flat = " ".join(public_cut.mask(cmd).split())
    return flat if len(flat) <= _CMD_MAX else flat[:_CMD_MAX - 1] + "…"


def _stage_of(res: RunResult) -> str:
    m = _STAGE_RE.search(res.error or "")
    return m.group(1) if m else (res.error_kind or "unrecorded")


def _dedupe(items: list[str]) -> list[str]:
    seen: dict[str, None] = {}
    for it in items:
        if it and it not in seen:
            seen[it] = None
    return list(seen)


def _adr_trigger_paths(error: str | None) -> list[str]:
    """Files from bin/adr-check's `Decision-trigger surfaces detected:` list."""
    return _dedupe(re.findall(r"(?m)^\s*- \[[^\]]+\] (\S+) —", error or ""))


def _unchecked_log_cmd(error: str | None) -> str:
    """The git command that lists a push the sync landed on but nobody checked. The error
    text names both commits; without them, the latest commits are the best guess."""
    m = re.search(r"checked ([0-9a-f]{7,40}) but the sync reset to unchecked ([0-9a-f]{7,40})",
                  error or "")
    return f"git log --oneline {m[1]}..{m[2]}" if m else "git log --oneline -10"


def _conflict_paths(error: str | None) -> list[str]:
    """Conflicted files: `Merge conflict in <path>` and the merge-tree probe form."""
    text = error or ""
    paths = re.findall(r"Merge conflict in (\S+)", text)
    for m in re.finditer(r"vs origin/master: ([^\n|]*)", text):
        paths.extend(p.strip() for p in m.group(1).split(","))
    return _dedupe(paths)


def _over_budget_paths(error: str | None) -> list[str]:
    """Per-file `FAIL  <path>  N bytes` lines; the `aggregate` line has no byte count after the path."""
    return _dedupe(re.findall(r"(?m)^FAIL  (\S+)  \d+ bytes", error or ""))


def _stale_doc_paths(error: str | None) -> list[str]:
    """Any `.md` path on a line that also mentions last_verified."""
    paths: list[str] = []
    for line in (error or "").splitlines():
        if "last_verified" in line:
            paths.extend(re.findall(r"[\w./-]+\.md", line))
    return _dedupe(paths)


def _path_lines(paths: list[str], limit: int) -> list[str]:
    """At most `limit` indented path lines, each cut to _BLOCK_MAX_PATH_LEN, plus `+N more`."""
    if limit <= 0:
        return []
    out = []
    for p in paths[:limit]:
        if len(p) > _BLOCK_MAX_PATH_LEN:
            p = p[:_BLOCK_MAX_PATH_LEN - 1] + "…"
        out.append(f"  {p}")
    if len(paths) > limit:
        out.append(f"  +{len(paths) - limit} more")
    return out


def _postplan_fix_cmd() -> str:
    """Absolute path of bin/postplan-fix in the checkout this runner lives in."""
    root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(root, "bin", "postplan-fix")


def human_block(res: RunResult, rc: int, worktree: str, log_path: str) -> str:
    """Plain-language message for an exit-3 stop: what broke, the exact fix, where the log is.

    Text only. `verdict_line` stays the one-line machine verdict; this is what a person
    reads. Paths come from the FULL res.error, never the 300-char `_flat` form. Returns
    "" for any rc but 3."""
    if rc != 3:
        return ""
    branch = res.slug or "This branch"
    fix_arg = str(res.pr_number) if res.pr_number else (res.slug or "")
    leaf = (res.slug or "branch").rsplit("/", 1)[-1]
    wt = worktree or "(the worktree folder)"
    log = log_path or "(see the run log)"
    if res.error_kind in ("rebase-conflict", *gitutil.REMOTE_HEAD_KINDS, "llm-usage-limit",
                          "llm-auth-expired",
                          "usage-pause-unconfirmed", "usage-pause-dirty"):
        key = res.error_kind
    elif res.error_kind == "local-gate":
        key = "gate-" + _reported_gate_class(res)
    else:
        key = "unknown"
    if key == "gate-adr" and res.adr_drafted:
        key = "gate-adr-drafted"

    err = res.error or ""
    paths: list[str] = []
    read_log = "Read the log named on the Log line below and fix what it reports"
    if key == "gate-adr":
        why = "This change adds a file that needs a decision record (ADR) before it can ship."
        paths = _adr_trigger_paths(err)
        steps = [f'bin/next-adr "{leaf}"',
                 "Fill in the file it prints, then add its row to the bottom of "
                 "ibl5/docs/decisions/README.md",
                 "bin/adr-check --commit"]
    elif key == "gate-adr-drafted":
        why = ("This change adds a file that needs a decision record (ADR). A draft is at "
               f"{res.adr_path}, but it did not pass the check yet.")
        paths = _adr_trigger_paths(err)
        steps = [f"Finish the draft at {res.adr_path} and make sure its row is at the "
                 "bottom of ibl5/docs/decisions/README.md",
                 "bin/adr-check --commit"]
    elif key == "gate-stale-base":
        why = "master moved on GitHub and this branch is behind it."
        steps = ["git fetch origin master", "git rebase origin/master"]
    elif key == "gate-byte-budget":
        kinds = _budget_kinds(res)
        # The capped-file check prints last, so the 800-char head can miss its FAIL line.
        paths = _over_budget_paths(_gate_text(res))
        why = " ".join(_BUDGET_KINDS[k][2] for k in kinds)
        steps = [_BUDGET_KINDS[k][3] for k in kinds]
        if kinds == ["rule"]:
            steps = ["Trim the file(s) above, or move detail into a *-detail.md file next to it"]
        elif kinds == ["rule", "skill"]:
            why = "A rule file and a skill file are both over their size limits."
        steps.append("bin/check-rules-byte-budget")
    elif key == "gate-doc-staleness":
        why = "A doc changed but its last_verified date was not updated."
        paths = _stale_doc_paths(err)
        steps = ["Set last_verified: to today's date in each doc above",
                 "bin/check-docs --since=master --no-staleness"]
    elif key == "gate-unknown":
        why = "A pre-commit or pre-push check refused the commit. The log shows which one."
        steps = [read_log]
    elif key == "rebase-conflict":
        why = "This branch and master both changed the same lines, so the rebase stopped."
        paths = _conflict_paths(err)
        steps = ["git fetch origin master", "git rebase origin/master",
                 "Fix each conflicted file, then run: git add <file> && git rebase --continue"]
    elif key == "remote-head-diverged":
        why = ("Someone pushed to this branch on GitHub, so GitHub's copy no longer "
               "matches this folder.")
        b = res.slug or "<branch>"
        steps = ["git fetch origin", f"git log --oneline HEAD..origin/{b}  (shows what was pushed)",
                 f"git rebase origin/{b}  (keeps their commits; to take GitHub's copy as is "
                 f"instead, run: git reset --hard origin/{b}, which deletes your uncommitted edits)"]
    elif key == gitutil.UNCHECKED_HEAD_KIND:
        why = ("Someone pushed to this branch on GitHub while the run was updating this folder. "
               "The folder now holds that push, and the run did not check it.")
        steps = [f"{_unchecked_log_cmd(err)}  (shows what was pushed)"]
    elif key == gitutil.UNCOMMITTED_KIND:
        why = ("This branch moved on GitHub, and this folder was not updated to match, to "
               "protect uncommitted work here (or git status could not be read).")
        steps = ["git status  (shows the edits and new files; if it fails, fix that first)",
                 "Commit them, or set them aside: git stash push --include-untracked"]
    elif key == gitutil.SYNC_FAILED_KIND:
        why = ("This branch moved on GitHub, and the run could not compare it with this folder "
               "or update the folder to match. The cause is below.")
        steps = ["git status  (check the state of this folder)",
                 "Fix what git's message reports; for a network error, wait and try again"]
        if "its remote branch is unknown" in err:
            # The harness's own cause: git printed no message to fix.
            steps[1] = f"Check out this PR's branch here: git switch {res.slug or '<branch>'}"
        elif "did not finish within" in err or "gh api " in err:
            # Also the harness's words: a command timed out, or GitHub gave no usable answer.
            steps[1] = "Wait a few minutes, then try again"
    elif key in ("llm-usage-limit", "usage-pause-unconfirmed"):
        why = "The Claude usage limit was reached before the ship step finished."
        steps = ["Wait for the limit to reset (the log shows the reset time)"]
    elif key == "llm-auth-expired":
        why = "The Claude sign-in on this computer has expired, so the ship step could not run."
        steps = ["In a command window, run claude and sign in again with /login",
                 "Re-run bin/post-plan-now"]
    elif key == "usage-pause-dirty":
        why = ("The usage gate paused a model call while it was editing the worktree, "
               "so the edit may be half done.")
        steps = [f"cd {wt} && git status && git diff  (check the interrupted edit)",
                 "Keep or revert the change, then re-run bin/post-plan-now"]
    else:
        why = "The ship step stopped and the log has the reason."
        steps = [read_log]

    outcome = (f"PR #{res.pr_number} was not updated." if res.pr_number
               else "No PR opened.")

    cmd = _cmd_text(res.error_cmd)
    detail: list[str] = []
    if key in ("unknown", *gitutil.REMOTE_HEAD_KINDS):
        detail.append(f"Stopped during: {_stage_of(res)}")
    if res.stacked_child_restart:
        detail.append(f"Stacked child: {res.stacked_child_restart}")
    if key in ("unknown", "gate-unknown", *gitutil.REMOTE_HEAD_KINDS):
        if cmd:
            detail.append(f"Command: {cmd}")
        src = res.error_output_tail or err
        if key in gitutil.REMOTE_HEAD_KINDS and src.startswith(f"{key}: "):
            src = src[len(key) + 2:]
        tail = _error_tail(src)
        if tail:
            detail.append("Evidence:" if key in gitutil.REMOTE_HEAD_KINDS else "Last error lines:")
            detail.extend(f"> {t}" for t in tail)

    def render(limit: int, show_detail: bool) -> str:
        lines = [f"{branch} did not ship. {outcome}", "", f"Why: {why}"]
        lines.extend(_path_lines(paths, limit))
        if show_detail and detail:
            lines += [""] + detail
        lines += ["", "Fix:", f"  1. cd {wt}"]
        n = 1
        for s in steps:
            n += 1
            lines.append(f"  {n}. {s}")
        lines += [f"  {n + 1}. bin/post-plan-now", ""]
        if res.error_kind == "rebase-conflict" and res.block_cause:
            lines.append("Cause: " + " ".join(res.block_cause.split()))
        if res.error_kind == "rebase-conflict" and res.conflict_fix_summary:
            clean = "".join(ch for ch in " ".join(public_cut.mask(res.conflict_fix_summary).split()) if ch.isprintable())[:300]
            lines.append("Headless Sonnet fix: tried once for this head and master tip; the lost-work proof still failed.")
            lines.append("Session summary (untrusted model text): " + clean)
        lines.append(f"Log: {log}")
        if fix_arg:
            lines += ["Or paste this to have Claude fix it:",
                      f"{_postplan_fix_cmd()} {shlex.quote(fix_arg)}"]
        return "\n".join(lines)

    block = render(_BLOCK_MAX_PATHS, True)
    if len(block) > _BLOCK_BUDGET:
        block = render(0, True)
    if len(block) > _BLOCK_BUDGET:
        block = render(0, False)
    return block


BLOCKED_SHIP_FILE = "blocked-ship.txt"


def write_blocked_ship(out_dir: str, res: RunResult, rc: int, worktree: str) -> None:
    """Write the human block for bin/post-plan-now to read. rc != 3 writes nothing.
    Best effort: an OSError is swallowed so this text never changes the exit code."""
    if rc != 3:
        return
    block = human_block(res, rc, worktree or "", _run_log_path())
    try:
        with open(os.path.join(out_dir, BLOCKED_SHIP_FILE), "w") as fh:
            fh.write(block + "\n")
    except OSError:
        pass


def _log_snapshot_regens(git, log) -> None:
    worktree = getattr(git, "worktree", "") or ""
    if worktree:
        for line in snapshot_regen.pop_audit_lines(worktree):
            log(f"phase2: {line}")


def _phase2_rebase(git, res, log) -> tuple[str, str]:
    """Phase 2 merge of origin/master, shared by the full path and rebase-only mode.

    Runs the LLM conflict resolver, the conflict ladder and the TREE-EQUIVALENT
    lost-work proof inside `rebase_onto` / `autoresolve_stacked_rebase`. Returns
    `(head sha, REBASE= line)`; an unresolved conflict or failed proof raises.
    """
    pre_rebase = git.head()
    conflict_resolved = None
    base = "origin/master"
    try:
        snapshot_regen.clear_audit_lines(getattr(git, "worktree", "") or "")
        base = _merge_target(git)
        if base == "origin/master":
            git.rebase_onto()  # pre-push policy: origin/master must be an ancestor of HEAD (bin/pre-push-adr-hook); rebase --onto, then a lease push
        else:
            # Stacked PR: merge the declared parent, never master (PR #3672 pulled ~355
            # master files into a stack). bin/pre-push-adr-hook accepts origin/<parent>
            # as an ancestor of HEAD. Rebase only the branch's own commits onto it.
            log(f"phase2: stacked base {base} -- rebasing onto it instead of origin/master")
            git.fetch_base(base)
            git.rebase_onto(base)
        # A plain sync the resolver settled can also carry accepted adapted lines.
        plain_resolution = getattr(git, "last_conflict_resolution", None)
        for line in audit_lines_for_adaptations(
                getattr(plain_resolution, "adapted_lines", ())):
            log(f"phase2: {line}")
        for path, cmd in getattr(git, "last_lockfile_regens", ()):
            log(f"phase2: lockfile regenerated: {path} via {cmd}")
        _log_snapshot_regens(git, log)
        res.conflict_rung = getattr(git, "last_conflict_rung", "") or None
        res.conflict_fix_summary = getattr(git, "last_conflict_fix_summary", "") or None
        res.retries.update(getattr(git, "conflict_review_retries", {}) or {})
        if res.retries.get("conflict-review"):
            log("phase2: conflict-review re-asked once (first reply carried no verdict token)")
    except HarnessError as e:
        res.conflict_rung = getattr(git, "last_conflict_rung", "") or None
        res.conflict_fix_summary = getattr(git, "last_conflict_fix_summary", "") or None
        if e.kind != "rebase-conflict":
            raise
        # DETECTION-TIME flag: recorded before the resolution attempt begins, so a
        # run that dies mid-resolution still leaves evidence that this run touched a
        # conflict. Arming the flag only on success would invert the fail-closed
        # property -- the same reason the skill sets it in its Phase 2 detection arm
        # and merely confirms it in step 7.
        log(f"phase2: CONFLICT_FLAG=set (rebase conflict detected on {git.branch()}) "
            "-- attempting stacked --onto auto-resolution")
        log(f"phase2: plain-path decline -- {cut_output(e.detail, 600)}")
        plain_conflicted = getattr(git, "last_conflict_files", ())
        log(f"phase2: conflicted paths (plain rebase) = {', '.join(plain_conflicted) or '-'}")
        if base != "origin/master":
            log(f"phase2: conflict against stacked base {base}; the --onto fallback "
                "targets origin/master, so it is skipped")
            raise
        conflict_resolved = git.autoresolve_stacked_rebase()
        if not conflict_resolved.resolved:
            log(f"phase2: conflict auto-resolution declined -- {conflict_resolved.reason}")
            onto_conflicted = getattr(git, "last_conflict_files", ())
            log(f"phase2: conflicted paths (--onto) = {', '.join(onto_conflicted) or '-'}")
            block_cause = _classify_rebase_block(
                git, pre_rebase, plain_conflicted, onto_conflicted,
                conflict_resolved.reason)
            log(f"phase2: rebase block {block_cause}")
            err = HarnessError(
                "rebase-conflict",
                f"{e.detail} | auto-resolve declined: {conflict_resolved.reason}",
            )
            err.block_cause = block_cause
            raise err from e
        log("phase2: conflict auto-resolved via --onto "
            f"{conflict_resolved.base_sha[:8]}; TREE-EQUIVALENT proved; "
            f"manifest={conflict_resolved.manifest_path} "
            f"notes={conflict_resolved.notes_path} "
            f"POST_RESOLUTION_SHA={conflict_resolved.post_resolution_sha}")
        _log_snapshot_regens(git, log)
        for line in audit_lines_for_adaptations(
                getattr(conflict_resolved, "adapted_lines", ())):
            log(f"phase2: {line}")
        if conflict_resolved.collapse_warn:
            log(f"phase2: {conflict_resolved.collapse_warn}")
        res.retries.update(getattr(git, "conflict_review_retries", {}) or {})
        if res.retries.get("conflict-review"):
            log("phase2: conflict-review re-asked once (first reply carried no verdict token)")
    sha = git.head()
    if conflict_resolved is not None:
        auto_files = (f"; auto-resolved conflict in {', '.join(conflict_resolved.resolved_files)}"
                      if conflict_resolved.resolved_files else "")
        rebase_line = ("REBASE=conflict auto-resolved via --onto; TREE-EQUIVALENT; "
                       f"manifest={conflict_resolved.manifest_path}{auto_files}")
    else:
        log(f"phase2: rebased onto {base}")
        # clean keeps the skill's spelling verbatim; rebased names the sync target
        rebase_line = ("REBASE=clean (HEAD already contains origin/master)"
                       if sha == pre_rebase else f"REBASE=rebased onto {base}")
    return sha, rebase_line


def _hold_fingerprint(plan, worktree) -> str:
    """The hold-record fingerprint for this run: one input rule for the recorder, the
    rebase-only gate and the post-rebase refresh. A plan that was not found hashes as ""."""
    return holdrepeat.fingerprint(plan.path if (plan and plan.found) else "", worktree or os.getcwd())


def _rebase_only_gate(git, gh, slug, worktree, out_dir, live, state_dir, mode, log,
                      *, plan=None) -> tuple[bool, str, int | None, str]:
    """Decide whether rebase-only mode may skip review. Returns (ok, reason, pr, hold).
    Declines unless the hold fingerprint (plan, diff, harness) still equals the record's.

    Fails toward the full path: any failed check or exception returns ok=False, so a
    wrong selection costs one normal run and never skips a review the tree needs.
    """
    def _no(why):
        log(f"phase2 rebase-only: ignored ({why}); running full path")
        return False, why, None, ""
    try:
        if mode == "replay":
            return _no("replay mode")
        if not (live or state_dir is not None):
            return _no("no state dir")
        hr_dir = _state_dir(out_dir, live, state_dir)
        if not holdrepeat.rebase_only_eligible(hr_dir, slug):
            return _no("last hold is not rebase-only eligible")
        staged = subprocess.run(["git", "-C", worktree, "diff", "--cached", "--quiet"],
                                capture_output=True, timeout=60)
        if staged.returncode != 0:
            return _no("uncommitted changes")
        tracking = gitutil.tracking_sha(git.branch(), worktree)
        if tracking and tracking != git.head():
            return _no("local HEAD differs from its tracking ref")
        pr = None
        if live:
            if not gh.pr_exists():
                return _no("no open PR")
            pr = gh.pr_number()
        cur_fp = _hold_fingerprint(plan, worktree)
        if not cur_fp:
            return _no("no hold fingerprint (plan not found or fingerprint failed)")
        if not holdrepeat.rebase_only_eligible(hr_dir, slug, current_fp=cur_fp):
            return _no("plan, diff or harness changed since the hold")
        rec = holdrepeat.load_record(hr_dir, slug) or {}
        hold = ",".join(str(n) for n in sorted({e[0] for e in rec.get("hold_set") or []}))
        return True, "eligible", pr, hold
    except Exception as e:  # noqa: BLE001 - fail toward the full path
        return _no(f"gate error {e!r}")


def _rebase_only_push(git, pr, hold, worktree, diff, log, out_dir, res, *, slug, live,
                      state_dir, plan) -> dict:
    """Merge origin/master, lease-push, refresh the record on an unchanged patch-id.
    Returns the rebase_only record. Sets no terminal."""
    pre_pid = fidelity.diff_patch_id(diff)
    pre_head = git.head()
    log(f"phase2 rebase-only: prior hold {{{hold}}} is human-only; merging origin/master, no review")
    try:
        target = _merge_target(git)
    except Exception as exc:  # noqa: BLE001 - the overlap review then holds as degraded
        log(f"phase2 rebase-only: merge target unread ({type(exc).__name__})")
        target = ""
    sha, rebase_line = _phase2_rebase(git, res, log)   # conflict resolver + LOST-hunk proof inside
    post_pid = fidelity.diff_patch_id(git.diff_vs_base())
    noop = sha == pre_head
    pushed = False
    if not noop:
        pushed = bool(_push_with_lease_retry(git, log, "rebase-only", pr=pr, worktree=worktree))
    refreshed = False
    if (pushed or noop) and pre_pid and pre_pid == post_pid:
        try:
            fp = _hold_fingerprint(plan, worktree)
            refreshed = holdrepeat.refresh_fingerprint(
                _state_dir(out_dir, live, state_dir), slug, fp,
                datetime.datetime.now(datetime.timezone.utc).isoformat())
        except Exception as e:  # noqa: BLE001 - a missed refresh only costs one full run
            log(f"phase2 rebase-only: record refresh failed ({e!r}); next cycle runs full")
    log(f"phase2 rebase-only: record_refreshed={refreshed}")
    return {"eligible": True, "hold": hold, "pre_patch_id": pre_pid,
            "post_patch_id": post_pid, "pushed": pushed, "noop": noop,
            "record_refreshed": refreshed, "rebase_line": rebase_line,
            "pre_head": pre_head, "target": target}


def _sticky_gate_verdict(gh, pr, log) -> str | None:
    """Verdict on the PR's last harness-posted sticky, for paths that run no review.

    None on any read failure, a foreign-author sticky, or an unrecognized terminal line.
    """
    try:
        return fidelity.sticky_arming_verdict(gh.pr_arm_sticky_body(pr))
    except Exception as exc:  # arming must never crash a finished run
        log(f"arm: sticky read FAILED for PR #{pr} ({type(exc).__name__})")
        return None


def _rebase_overlap(worktree, pre_head, target) -> tuple[list[str], str]:
    """Files both the PR and the master commits a rebase pulled in changed, and master's
    diff for them. Both listings skip rename detection, which would hide the old path; a
    file the PR renamed also brings in its new path. Raises on a git failure; the caller
    holds on that."""
    def run(*args):
        return subprocess.run(["git", "-C", worktree, *args], capture_output=True, text=True,
                              check=True, timeout=120).stdout

    def names(a, b):
        out = run("diff", "-z", "--no-renames", "--name-only", a, b)
        return set(filter(None, out.split("\0")))
    old_base = run("merge-base", pre_head, target).strip()
    overlap = names(old_base, target) & names(target, "HEAD")
    fields = iter(filter(None, run("diff", "-z", "--name-status", "-M", target, "HEAD").split("\0")))
    renamed_to = set()
    for status in fields:
        path = next(fields)
        if status.startswith("R"):  # status, old, new
            new = next(fields)
            if path in overlap:
                renamed_to.add(new)
    files = sorted(overlap | renamed_to)
    master_diff = run("diff", old_base, target, "--", *files) if files else ""
    return files, master_diff


def _jsb_proof_check(gh, plan, worktree, log):
    """The jsb-native answer for this PR. A crash is `could-not-run`, which holds the PR."""
    try:
        got = jsb_proof.check_pr(plan_text=_slim_plan_text(plan), pr_body=gh.pr_body() or "",
                                 worktree=worktree or ".")
    except Exception as exc:  # noqa: BLE001 - an unreadable answer must never clear
        got = jsb_proof.StageResult(state="could-not-run",
                                    reason=f"the check stopped on {type(exc).__name__}")
    log(f"jsb-proof: {got.state} {got.reason}")
    return got


def _left_out_files(worktree, target, files) -> list[str]:
    """`<status> <path>` for each file the PR changes that is not in `files`. A rename reads
    as a D and an A, as it does in a diff limited to one path. Raises on a git failure; the
    caller degrades the review, which holds."""
    fields = subprocess.run(
        ["git", "-C", worktree, "diff", "-z", "--no-renames",
         "--name-status", f"{target}...HEAD"],
        capture_output=True, text=True, check=True, timeout=120).stdout.split("\0")
    shown = set(files)
    return [f"{status} {path}" for status, path in zip(fields[::2], fields[1::2])
            if path not in shown]


def _delta_files_review(git, gh, llm, worktree, plan, files, log, *, tag, pr,
                        master_context="") -> dict:
    """Run the slim seat on only `files` of the PR's diff against master, for paths that
    skip the full review. Returns {"files", "important", "degraded", "skipped"}.
    Never raises: a failure returns degraded=True."""
    out = {"files": sorted(files or []), "important": 0, "degraded": False, "skipped": None,
           "findings": []}
    if not out["files"]:
        out["skipped"] = "no files to review"
        return out
    try:
        target = _merge_target(git)
        diff = subprocess.run(["git", "-C", worktree or ".", "diff", f"{target}...HEAD", "--",
                               *out["files"]], capture_output=True, text=True, check=True,
                              timeout=120).stdout
        if not diff.strip():
            out["skipped"] = "no PR change in these files"
            log(f"phase7 {tag}: the PR changes none of these files; no review")
            return out
        left_out = _left_out_files(worktree or ".", target, out["files"])
        meta = gh.pr_meta() or {}
        jsb = _jsb_proof_check(gh, plan, worktree, log)
        section = jsb_proof.harness_section(jsb)
        checks = "\n\n".join(p for p in (slim_review.NO_DIGEST_SECTION, section) if p)
        rec = slim_review.run(llm, worktree or ".", diff, _slim_plan_text(plan), pr,
                              meta.get("title", "") or "", gh.pr_body() or "", git.branch(),
                              log, master_context=master_context,
                              **({"left_out": left_out} if left_out else {}),
                              harness_checks=checks)
        rec = jsb_proof.apply_hold(rec, jsb)
        out["findings"] = [str(f) for f in rec.get("important") or ()]
        out["important"] = len(out["findings"])
        out["degraded"] = bool(rec.get("degraded"))
    except Exception as exc:  # arming must never crash a finished run
        log(f"phase7 {tag}: interdiff review FAILED ({type(exc).__name__})")
        out["degraded"] = True
    log(f"phase7 {tag}: slim review of {len(out['files'])} file(s): "
        f"important={out['important']} degraded={out['degraded']}")
    return out


def _rebase_overlap_review(git, gh, llm, worktree, plan, ro, pr, log) -> dict:
    """Review the overlap files with master's change as context. Never raises."""
    if not ro.get("pushed"):
        return {"files": [], "important": 0, "degraded": False,
                "skipped": "push did not land"}
    try:
        if not ro.get("pre_head") or not ro.get("target"):
            raise HarnessError("rebase-overlap", "rebase base unknown")
        files, master_diff = _rebase_overlap(worktree or ".", ro["pre_head"], ro["target"])
    except Exception as exc:  # arming must never crash a finished run
        log(f"phase2 rebase-only: overlap review FAILED ({type(exc).__name__})")
        return {"files": [], "important": 0, "degraded": True, "skipped": None}
    return _delta_files_review(git, gh, llm, worktree, plan, files, log, tag="rebase-only",
                               pr=pr, master_context=master_diff)


def _arm_after_delta_review(gh, pr, log, review: dict, label: str, *,
                            verdict: str | None) -> bool:
    """Arm unless the slim hold line, the delta review or the sticky's plan-fidelity
    verdict holds. A delta finding's text goes into the sticky's hold reason. Never raises."""
    if review["degraded"] or review["important"]:
        why = f"{label} " + ("degraded" if review["degraded"]
                             else f"found {review['important']} important finding(s)")
        texts = [" ".join(t.split()) for t in (review["findings"] if "findings" in review else ())]
        if texts:
            why += ": " + "; ".join(texts)
        return _decline_arm(gh, pr, log, why, important=review["important"],
                            degraded=review["degraded"])
    return _arm_open_pr(gh, pr, log, verdict=verdict, source="last sticky")


def _rebase_only(res, git, gh, pr, hold, worktree, diff, log, out_dir, *, slug, live, state_dir,
                 plan, llm=None):
    """Merge origin/master, push, and stop. Arms unless the sticky's slim hold line holds
    or a slim review of the files both the PR and the new master commits changed finds an
    important issue. Posts no new sticky."""
    ro = _rebase_only_push(git, pr, hold, worktree, diff, log, out_dir, res, slug=slug,
                           live=live, state_dir=state_dir, plan=plan)
    res.pr_number = pr
    res.rebase_only = ro
    log(f"phase2 rebase-only: {ro['rebase_line']}; pushed={ro['pushed']} noop={ro['noop']} "
        f"patch_id_unchanged={bool(ro['pre_patch_id']) and ro['pre_patch_id'] == ro['post_patch_id']}")
    res.terminal = TerminalState.REBASED_HELD
    ro["arm_verdict"] = _sticky_gate_verdict(gh, pr, log)
    if _slim_hold(gh, pr, None, log) or not fidelity.verdict_allows_arm(ro["arm_verdict"]):
        ro["armed"] = _arm_open_pr(gh, pr, log, verdict=ro["arm_verdict"],
                                   source="last sticky")
    else:
        ro["interdiff"] = _rebase_overlap_review(git, gh, llm, worktree, plan, ro, pr, log)
        ro["armed"] = _arm_after_delta_review(gh, pr, log, ro["interdiff"],
                                              "rebase-only overlap review",
                                              verdict=ro["arm_verdict"])
    return _finish(res, out_dir)


def _red_ci_rescue_gate(git, gh, slug, worktree, out_dir, live, state_dir, mode, log, plan
                        ) -> tuple[bool, str, int | None, str, str]:
    """Decide whether a red-CI rescue may skip review. Returns (ok, reason, pr, hold, fp).
    Fails toward the full path on any failed check or exception."""
    def _no(why):
        log(f"phase2 red-ci-rescue: ignored ({why}); running full path")
        return False, why, None, "", ""
    try:
        if mode == "replay":
            return _no("replay mode")
        if not (live or state_dir is not None):
            return _no("no state dir")
        hr_dir = _state_dir(out_dir, live, state_dir)
        fp = _hold_fingerprint(plan, worktree)
        if not fp:
            return _no("fingerprint unavailable")
        if not holdrepeat.human_only_names(hr_dir, slug, fp):
            return _no("last hold is not owner-only or human-only, or the record is stale")
        if holdrepeat.red_ci_attempted(hr_dir, slug, fp):
            return _no("ci-fix-only already ran on this tree")
        staged = subprocess.run(["git", "-C", worktree, "diff", "--cached", "--quiet"],
                                capture_output=True, timeout=60)
        if staged.returncode != 0:
            return _no("uncommitted changes")
        tracking = gitutil.tracking_sha(git.branch(), worktree)
        if tracking and tracking != git.head():
            return _no("local HEAD differs from its tracking ref")
        pr = None
        if live:
            if not gh.pr_exists():
                return _no("no open PR")
            pr = gh.pr_number()
            if gh.pr_auto_merge_armed(pr):
                return _no("auto-merge is armed or unreadable")
        rec = holdrepeat.load_record(hr_dir, slug) or {}
        hold = ",".join(str(n) for n in sorted({e[0] for e in rec.get("hold_set") or []}))
        return True, "eligible", pr, hold, fp
    except Exception as e:  # noqa: BLE001 - fail toward the full path
        return _no(f"gate error {e!r}")


_RED_CI_PENDING_STATES = frozenset({"PENDING", "QUEUED", "IN_PROGRESS", "WAITING",
                                    "REQUESTED", "EXPECTED"})


def _red_ci_checks_settled(gh, pr) -> bool:
    """True only when gh pr checks lists at least one check and none is still running.
    Any read error or an empty list is unsettled (fail closed: no ci-fix)."""
    try:
        checks = gh.pr_checks_json(pr) or []
    except Exception:  # noqa: BLE001
        return False
    return bool(checks) and all(
        str(c.get("state", "")).upper() not in _RED_CI_PENDING_STATES for c in checks)


RED_CI_UNREVIEWED_TITLE = "Unreviewed ci-fix commits (red-CI rescue)"
RED_CI_COMMITS_UNKNOWN = "(commit list unavailable; check the PR's newest commits)"
RED_CI_STICKY_ANCHOR = "<details><summary>Audit trail</summary>"


def _first_parent_commits(worktree, base, head, *, master="") -> list[str]:
    """`<short sha> <subject>` for each non-merge first-parent commit in head that base
    lacks. First-parent drops the master commits a dep catch-up merge brings in. A
    catch-up rebase rewrites base's commits and puts new master commits under them:
    `--cherry-pick` drops the rewritten copies and `^master` drops master's commits.
    A master ref that does not resolve is left out. A git error returns one placeholder
    line, so the comment, sticky block and DM still go out."""
    if not base or not head or base == head:
        return []
    wt = worktree or "."
    argv = ["git", "-C", wt, "log", "--first-parent", "--no-merges", "--right-only",
            "--cherry-pick", "--format=%h %s", f"{base}...{head}"]
    try:
        if master and subprocess.run(
                ["git", "-C", wt, "rev-parse", "--verify", "--quiet", f"{master}^{{commit}}"],
                capture_output=True, text=True, timeout=60).returncode == 0:
            argv.append(f"^{master}")
        out = subprocess.run(argv, capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return [RED_CI_COMMITS_UNKNOWN]
    if out.returncode != 0:
        return [RED_CI_COMMITS_UNKNOWN]
    return [ln for ln in out.stdout.splitlines() if ln.strip()]


def _red_ci_adopted_note(adopted) -> str:
    """What happens next when a stacked child's merge stopped ci-fix. The same run restarts
    and may arm, so this text promises no hold."""
    prs = ", ".join(f"#{n}" for n in adopted.child_prs)
    return (f"Stacked child PR(s) {prs} merged into this branch during ci-fix, so this "
            "run starts over on the new head. Auto-merge stays off until that pass "
            "decides.")


def _red_ci_unreviewed_body(commits, where: str, adopted=None) -> str:
    """The notice body; `where` is "the sticky comment's" or "this comment's".
    `adopted` is the StackedChildAdopted that stopped ci-fix, if one did."""
    if adopted:
        next_step = _red_ci_adopted_note(adopted)
    else:
        next_step = ("This PR stays held. Auto-merge was not armed. "
                     "The next post-plan cycle runs a full review.")
    items = []
    for c in commits:
        if c == RED_CI_COMMITS_UNKNOWN:
            items.append(f"- {c}")
        else:
            sha, _, subject = c.partition(" ")
            items.append(f"- `{sha}` {subject}")
    return ("The red-CI rescue rebased this PR onto origin/master and ran ci-fix with no "
            f"review and no fidelity pass. These commits are newer than {where} "
            "**Reviewed diff:** line:\n\n"
            + "\n".join(items)
            + "\n\n" + next_step)


def _red_ci_mark_sticky(gh, log, pr, block) -> None:
    """Insert block above the verdict sticky's audit trail. Every existing line stays."""
    try:
        lines = (gh.pr_sticky_body(pr) or "").splitlines()
        if RED_CI_STICKY_ANCHOR not in lines:
            log("phase7 red-ci-rescue: sticky not marked (no sticky or no audit trail)")
            return
        at = len(lines) - 1 - lines[::-1].index(RED_CI_STICKY_ANCHOR)
        lines[at:at] = block.splitlines() + [""]
        _write_sticky(gh, pr, "\n".join(lines) + "\n", log)
    except (HarnessError, OSError, subprocess.SubprocessError) as e:
        log(f"phase7 red-ci-rescue: sticky not marked ({e!r})")


def _pushed_head(git, worktree, local_head) -> str:
    """The branch head the remote holds after ci-fix. A gate-path edit or a failed push
    leaves the fix commit only in the local branch, so local HEAD can be ahead of it.
    A git without a push remote (test fakes, replay) reports its local HEAD."""
    remote = getattr(git, "push_remote", None)
    if not remote:
        return local_head
    try:
        return gitutil.tracking_sha(git.branch(), worktree, remote=remote) or local_head
    except (HarnessError, OSError, subprocess.SubprocessError):
        return local_head


def _red_ci_notice(gh, log, slug, pr, info, adopted=None) -> None:
    """After ci-fix ran: a comment and a sticky block when it pushed commits, one DM always.
    `adopted` is the StackedChildAdopted that stopped ci-fix, if one did: the same run then
    restarts, so every notice says that and leaves out the next-cycle line."""
    commits = list(info.get("ci_fix_commits") or [])
    if commits:
        try:
            gh.post_review_summary(pr, RED_CI_UNREVIEWED_TITLE,
                                   _red_ci_unreviewed_body(commits, "the sticky comment's",
                                                           adopted))
        except (HarnessError, OSError, subprocess.SubprocessError):
            log("phase7 red-ci-rescue: unreviewed-commits comment not posted")
        block = ("### " + RED_CI_UNREVIEWED_TITLE + "\n\n"
                 + _red_ci_unreviewed_body(commits, "this comment's", adopted))
        _red_ci_mark_sticky(gh, log, pr, block)
    final = info.get("final_ci_exit")
    if final == 0:
        ci = "green"
    elif final is None:
        ci = "unknown (the loop stopped early)"
    else:
        ci = f"still red ({final})"
    local = list(info.get("ci_fix_local_commits") or [])
    msg = (f"red-CI rescue on {slug} PR #{pr}: rebased onto origin/master, then ci-fix ran "
           "with no review.\n"
           f"CI after ci-fix: {ci}\n")
    if local:
        msg += f"ci-fix commits not pushed, local to the worktree only ({len(local)}):\n"
        msg += "".join(f"  {c}\n" for c in local)
    if commits:
        msg += f"Unreviewed ci-fix commits ({len(commits)}):\n"
        msg += "".join(f"  {c}\n" for c in commits)
    else:
        msg += "ci-fix pushed no commits.\n"
    if adopted is not None:
        msg += _red_ci_adopted_note(adopted) + "\n"
    else:
        msg += ("The PR stays held and auto-merge is not armed. The next post-plan cycle "
                f"runs {'a full review' if commits else 'the full path'}.\n")
    msg += f"  {HOLD_REPEAT_PR_URL}{pr}"
    if not _dm(msg):
        log("phase7 red-ci-rescue: DM not sent")


def _rescue_interdiff_review(git, gh, llm, worktree, plan, commits, pr, log) -> dict:
    """Review the files the pushed CI-fix commits changed. Never raises.

    `commits` holds `_first_parent_commits` lines (`<short sha> <subject>`). No pushed
    commit means the PR's tree carries no unreviewed change. The unknown-list placeholder
    holds. `diff-tree` without `-m` prints nothing for a merge commit, so a master merge
    adds no files.
    """
    if not commits:
        return {"files": [], "important": 0, "degraded": False,
                "skipped": "no pushed ci-fix commits"}
    try:
        if RED_CI_COMMITS_UNKNOWN in commits:
            raise HarnessError("rescue-interdiff", "ci-fix commit list unavailable")
        files: set[str] = set()
        for line in commits:
            sha = line.split()[0]
            files.update(filter(None, subprocess.run(
                ["git", "-C", worktree or ".", "diff-tree", "-z", "--no-commit-id",
                 "--name-only", "-r", sha],
                capture_output=True, text=True, check=True, timeout=60).stdout.split("\0")))
    except Exception as exc:  # arming must never crash a finished run
        log(f"phase7 red-ci-rescue: interdiff review FAILED ({type(exc).__name__})")
        return {"files": [], "important": 0, "degraded": True, "skipped": None}
    return _delta_files_review(git, gh, llm, worktree, plan, sorted(files), log,
                               tag="red-ci-rescue", pr=pr)


def _red_ci_rescue(res, git, gh, llm, pr, hold, worktree, diff, log, out_dir, *, slug, live,
                   state_dir, plan, mode, fixture, run_started):
    """Rebase and push like rebase-only, wait for CI, and run ci-fix alone when a check
    other than human-signoff is red after every check settled. After a CI fix it runs the
    slim seat on only the fix's changed files and arms unless that review or the sticky's
    slim hold line holds; every branch ends REBASED_HELD with its name in
    res.red_ci_rescue["outcome"]."""
    log(f"phase2 red-ci-rescue: prior hold {{{hold}}} is owner-only or human-only; "
        "rebasing, no review")
    ro = _rebase_only_push(git, pr, hold, worktree, diff, log, out_dir, res, slug=slug,
                           live=live, state_dir=state_dir, plan=plan)
    res.pr_number = pr
    res.rebase_only = ro
    info = {"outcome": "", "hold": hold, "ci_fix_ran": False, "ci_fix_commits": [],
            "ci_fix_local_commits": [], "final_ci_exit": None, "attempt_marked": False}

    def end(outcome):
        info["outcome"] = outcome
        res.red_ci_rescue = info
        log(f"phase7 red-ci-rescue: outcome={outcome}")
        res.terminal = TerminalState.REBASED_HELD
        return _finish(res, out_dir)

    def mark():
        fp_now = _hold_fingerprint(plan, worktree)
        info["attempt_marked"] = holdrepeat.mark_red_ci_attempt(
            _state_dir(out_dir, live, state_dir), slug, fp_now)
        return info["attempt_marked"]

    if not ro["pushed"] and not ro["noop"]:
        return end("push-failed")
    if not ro["pre_patch_id"] or ro["pre_patch_id"] != ro["post_patch_id"]:
        return end("patch-id-changed")
    outcome, sha = _phase7_rewatch(gh, log, res, worktree, pr, git.head(), out_dir, run_started)
    info["final_ci_exit"] = outcome.exit_code
    if outcome.exit_code == 0:
        return end("green")
    if outcome.exit_code != 8 or (cifix.triage(outcome.failed)[0] != "green"
                                  and not _red_ci_checks_settled(gh, pr)):
        mark()
        return end("unsettled")
    if cifix.triage(outcome.failed)[0] == "green":
        return end("signoff-only")
    if not mark():
        return end("marker-failed")
    if gh.pr_auto_merge_armed(pr):  # re-check before ci-fix
        return end("armed")
    pre_fix = sha
    adopted_child = None
    loop_returned = False
    info["final_ci_exit"] = None

    def cleanup():
        info["ci_fix_ran"] = True
        gh.pr_disable_auto_merge(pr)  # red-CI rescue disarm
        local_head = git.head()
        pushed_head = _pushed_head(git, worktree, local_head)
        # A reconcile that did not finish may have left the folder or the tracking ref on a
        # commit nobody checked. End both lists at the heads recorded before that move. Only
        # a stopped ci-fix reads the record: after a normal return these lists feed the
        # review that allows arming, so they must come from the real heads.
        prior = None if loop_returned else gitutil.prior_heads(worktree)
        if prior is not None:
            local_head, pushed_head = prior.local, prior.pushed
        elif adopted_child is not None:
            local_head = pushed_head = adopted_child.prior_sha
        master = _merge_target(git)
        info["ci_fix_commits"] = _first_parent_commits(worktree, pre_fix, pushed_head,
                                                       master=master)
        info["ci_fix_local_commits"] = _first_parent_commits(worktree, pushed_head,
                                                             local_head, master=master)
        res.red_ci_rescue = info
        _red_ci_notice(gh, log, slug, pr, info, adopted_child)

    gitutil.forget_prior_heads(worktree)   # a record from before ci-fix says nothing here
    global _active_rescue_cleanup
    _active_rescue_cleanup = cleanup
    try:
        sha, outcome = _ci_fix_loop(
            git, gh, llm, log, res, worktree=worktree, pr=pr, sha=sha, outcome=outcome,
            out_dir=out_dir, mode=mode, fixture=fixture, run_started=run_started,
            md_state_dir=_state_dir(out_dir, live, state_dir), slug=slug)
        loop_returned = True
        _plan_guard_sync(llm, git, plan, log, out_dir=out_dir, live=live,
                         state_dir=state_dir, slug=slug)
        info["final_ci_exit"] = outcome.exit_code
    except StackedChildAdopted as sc:
        adopted_child = sc  # read by cleanup()
        raise
    finally:
        # Cleared only after cleanup returns, so a SIGTERM mid-cleanup runs it again:
        # a repeated notice is better than a lost one.
        try:
            cleanup()
        finally:
            _active_rescue_cleanup = None
    # After the red-CI rescue disarm in cleanup(): arm only when the sticky's slim hold
    # line and a slim review of the CI fix's files both pass.
    info["arm_verdict"] = _sticky_gate_verdict(gh, pr, log)
    if _slim_hold(gh, pr, None, log) or not fidelity.verdict_allows_arm(info["arm_verdict"]):
        info["armed"] = _arm_open_pr(gh, pr, log, verdict=info["arm_verdict"],
                                     source="last sticky")
    else:
        info["interdiff"] = _rescue_interdiff_review(git, gh, llm, worktree, plan,
                                                     info["ci_fix_commits"], pr, log)
        info["armed"] = _arm_after_delta_review(gh, pr, log, info["interdiff"],
                                                "red-CI rescue interdiff review",
                                                verdict=info["arm_verdict"])
    return end("ci-fixed" if outcome.exit_code == 0 else "ci-fix-failed")


def _thread_rescue_gate(git, gh, slug, worktree, out_dir, live, state_dir, mode, log
                        ) -> tuple[bool, str, int | None]:
    """Decide whether a thread rescue may run. Returns (ok, reason, pr).
    Fails closed on any failed check or exception: the mode never runs the full path."""
    def _no(why):
        log(f"phase4.5 thread-rescue: not eligible ({why})")
        return False, why, None
    try:
        if mode == "replay":
            return _no("replay mode")
        if not live or not gh.pr_exists():
            return _no("no open PR")
        staged = subprocess.run(["git", "-C", worktree, "diff", "--cached", "--quiet"],
                                capture_output=True, timeout=60)
        if staged.returncode != 0:
            return _no("uncommitted changes")
        tracking = gitutil.tracking_sha(git.branch(), worktree)
        if tracking and tracking != git.head():
            return _no("local HEAD differs from its tracking ref")
        pr = gh.pr_number()
        if not gh.pr_auto_merge_armed(pr):
            return _no("auto-merge is not armed")
        ids = gh.pr_thread_ids(pr, strict=True)
        if ids is None:
            return _no("thread query failed")
        threads = fetch_trusted_threads(gh, pr, ids, include_outdated=True)
        if threads is None:
            return _no("thread query failed")
        important = sum(1 for t in threads if t.get("label") not in NON_HOLDING_LABELS)
        if important == 0:
            return _no("no important open threads")
        return True, "eligible", pr
    except Exception as e:  # noqa: BLE001 - fail closed
        return _no(f"gate error {e!r}")


def _thread_rescue(res, git, gh, llm, pr, worktree, log, out_dir, *, slug, live, state_dir,
                   plan):
    """Run Phase 4.5 alone on an armed PR. Important declines stay open. A push disarms
    first, then reruns the slim seat and starts /pr-review. Never arms.
    It does not rebase up front, but a push the pre-push hook denies for a stale base
    rebases onto origin/master and pushes again (_push_with_lease_retry). Every branch
    ends REBASED_HELD with its name in res.thread_rescue["outcome"]."""
    res.pr_number = pr
    info = {"outcome": "", "held_for_owner": [], "fixed": 0, "pushed_head": None}

    def end(outcome):
        info["outcome"] = outcome
        res.thread_rescue = info
        log(f"thread rescue: outcome={outcome}")
        res.terminal = TerminalState.REBASED_HELD
        return _finish(res, out_dir)

    pre_posting_ids = gh.pr_thread_ids(pr, strict=True)  # this mode posts no threads
    if pre_posting_ids is None:
        return end("not-eligible: thread query failed")  # the tick reads this as "retry"
    head0 = git.head()
    pushed: dict = {"n": 0, "head": None}
    disarm_tried: list[bool] = []

    def _disarm():
        disarm_tried.append(True)
        return _disarm_for_push(gh, pr, log)

    def _report_partial(then):
        # An earlier thread's fix reached GitHub before this failure. Say so, and get
        # that head reviewed; auto-merge is already off.
        info["fixed"] = pushed["n"]
        info["pushed_head"] = pushed["head"]
        _plan_guard_sync(llm, git, plan, log, out_dir=out_dir, live=live,
                         state_dir=state_dir, slug=slug)
        _plan_guard_hold_now(gh, pr, log)
        _decline_arm(gh, pr, log, f"thread rescue pushed {pushed['n']} fix(es), then {then}")

    try:
        res.thread_ingestion = _run_thread_ingestion_phase(
            gh, llm, git, worktree, pr, pre_posting_ids, out_dir, log, res,
            outcome_log_path=os.path.join(_state_dir(out_dir, live, state_dir),
                                          outcome_log.LOG_BASENAME),
            hold_important_declines=True,
            before_push=_disarm, pushed=pushed)
    except HarnessError as e:
        if e.kind == "secret-scan" and disarm_tried:
            # The run still ends on the scan. Tell the owner on the PR first.
            if pushed["n"]:
                _report_partial("the secret scan stopped a later commit")
            else:
                _decline_arm(gh, pr, log, "the secret scan stopped a thread-rescue commit "
                             "after auto-merge was turned off")
        if e.kind != "push-failed":
            raise
        log(f"thread rescue: push failed ({e.detail})")
        if pushed["n"]:
            _report_partial("a later push failed")
            return end("partial-push")
        if "disarm" in (e.detail or ""):
            return end("disarm-unconfirmed")
        # before_push already turned auto-merge off, so say so where the owner looks.
        _decline_arm(gh, pr, log, "thread rescue push failed after auto-merge was turned off")
        return end("push-failed")
    _plan_guard_sync(llm, git, plan, log, out_dir=out_dir, live=live,
                     state_dir=state_dir, slug=slug)
    _plan_guard_hold_now(gh, pr, log)  # /pr-review's settle step reads only the sticky
    tally = res.thread_ingestion
    info["fixed"] = tally.get("fixed", 0)
    info["held_for_owner"] = list(tally.get("held_for_owner") or [])
    if git.head() == head0:
        if tally.get("error"):
            info["error"] = tally["error"]
            return end("fix-failed")
        if tally.get("reason") == "cap-or-api-error":
            return end("not-eligible: thread query failed")
        if info["held_for_owner"]:
            return end("held-for-owner")
        return end("fix-skipped" if tally.get("skipped") else "nothing-pushed")
    info["pushed_head"] = _pushed_head(git, worktree, git.head())
    commits = _first_parent_commits(worktree or ".", head0, git.head(), master=_merge_target(git))
    fix_review = _rescue_interdiff_review(git, gh, llm, worktree, plan, commits, pr, log)
    slim_held = bool(fix_review["degraded"] or fix_review["important"])
    if slim_held:
        why = "thread-rescue fix review " + (
            "degraded" if fix_review["degraded"]
            else f"found {fix_review['important']} important finding(s)")
        texts = [" ".join(t.split()) for t in fix_review.get("findings") or ()]
        if texts:
            why += ": " + "; ".join(texts)
        _decline_arm(gh, pr, log, why, important=fix_review["important"],
                     degraded=fix_review["degraded"], newer_code=True)
    return end("slim-held" if slim_held else "pushed-awaiting-review")


def _dm(msg: str) -> bool:
    """Send one operator DM. True only on exit 0. HOLDREPEAT_DM_CMD overrides the command."""
    repo_root = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    dm_cmd = os.environ.get("HOLDREPEAT_DM_CMD") or os.path.join(repo_root, "bin", "discord-dm")
    try:
        proc = subprocess.run([dm_cmd, "--quiet", "--no-fallback", msg],
                              capture_output=True, text=True, timeout=60)
    except (OSError, subprocess.SubprocessError):
        return False
    return proc.returncode == 0


HOLD_REPEAT_PR_URL = "https://github.com/a-jay85/IBL5/pull/"


def _hold_repeat_note(res: RunResult) -> str:
    """Display-only RESULT-line suffix: a held run that repeated a structural hold."""
    arm, hr = res.arm, res.hold_repeat
    if arm is None or arm.armed or not hr:
        return ""
    if hr.get("action") not in ("repeat-dm", "repeat-silent"):
        return ""
    nums = ",".join(str(r[0]) for r in hr.get("reasons") or [])
    return f" hold-repeat={hr.get('repeat_count')}x ({nums}) dm={hr.get('dm')}"


HOLD_REASONS_CAP = 300


def _hold_reasons_note(res: RunResult) -> str:
    """Display-only RESULT-line suffix ` hold=(7) reason; (8) reason` for a held run.
    Same text as the audit.log `phase6.5: HELD` line, flattened, redacted, capped."""
    arm = res.arm
    if arm is None or arm.armed or not arm.holds:
        return ""
    text = "; ".join(f"({c.number}) {c.reason or c.name}" for c in arm.holds)
    text = " ".join(public_cut.mask(text).split())
    if len(text) > HOLD_REASONS_CAP:
        text = text[:HOLD_REASONS_CAP - 1] + "…"
    return f" hold={text}"


def _prose_hold_note(res: RunResult) -> str:
    """Display-only RESULT-line suffix naming the prose check as a hold cause.

    Non-empty only when the run is held, condition (16) is blocked, and the
    pre-push meta-check failures include the prose check. Condition (16) also
    blocks on post-pr failures and UNKNOWN state, which never populate
    meta_check_failures, so both signals are required.
    """
    arm = res.arm
    if arm is None or arm.armed:
        return ""
    if not any(c.number == 16 for c in arm.holds):
        return ""
    names = [f.get("name") for f in (res.meta_check_failures or [])]
    if prosefix.PROSE_CHECK not in names:
        return ""
    return f" held-by=prose-check ({prosefix.PROSE_CHECK} failed pre-push)"


def verdict_line(res: RunResult, rc: int, pull_base: str = "") -> str:
    """The RESULT line, plus the adopted stacked child PRs when a restart ran and
    the backlog issues GitHub will close on merge (when checked)."""
    line = _base_verdict_line(res, rc, pull_base)
    if res.stacked_child_restart:  # name adopted child PRs in the RESULT line
        line += " Stacked child: " + " ".join(res.stacked_child_restart.split()) + "."
    if res.backlog_closes == "none":
        line += " Closes no backlog item."
    elif res.backlog_closes:
        line += f" Closes on merge: {res.backlog_closes}."
    return line


def _base_verdict_line(res: RunResult, rc: int, pull_base: str = "") -> str:
    """The one line a watcher greps for — printed FIRST, before the stats lines.

    Every terminal branch produces one, and every branch names its outcome in the
    words a `Monitor` filter actually looks for (RESULT / complete / FAILED /
    ERROR / conflict / `PR #` / `pull/`). A happy-path-only verdict is the same
    bug as no verdict: silence would still be indistinguishable from "running"."""
    # A HarnessError detail can be multi-line (captured stderr). The verdict must
    # stay ONE line — a watcher reads it with `head -1`, and each newline would
    # otherwise become its own Monitor event.
    def _flat(s: str, limit: int = 300) -> str:
        s = " ".join(public_cut.mask(s).split())   # masked first, while its lines are whole
        return s[:limit] + "…" if len(s) > limit else s

    if rc == PAUSE_EXIT:
        return (f"RESULT: post-plan PAUSED at {res.error.split(': ', 1)[-1]} (usage gate); "
                "the usage-gate coordinator resumes it after the reset.")
    pr = ""
    if res.pr_number:
        pr = f" PR #{res.pr_number}"
        if pull_base:
            pr += f" {pull_base}/{res.pr_number}"

    if rc == 3:
        if res.error_kind == "rebase-conflict":
            # Name the conflicted path. Any branch can hit this arm (a plain branch whose
            # file master edited and the branch deleted, too), so "stacked" would mislead.
            detail = _flat(res.error)
            detail = f" {detail}" if detail else ""
            cause = _flat(res.block_cause or "")
            cause = f" Cause: {cause}." if cause else ""
            return ("RESULT: post-plan BLOCKED — rebase conflict, "
                    "human required; ERROR terminal=failed, no PR opened."
                    f"{detail}{cause} Resolve the rebase, then re-run bin/post-plan-now.")
        if res.error_kind == PRECOMMIT_HANG:
            m = re.search(r"hung past (\d+)s", res.error or "")
            secs = f"{m.group(1)}s" if m else "its timeout"
            return ("RESULT: post-plan BLOCKED — the pre-commit hook hung past "
                    f"{secs} and was killed; ERROR terminal=failed kind=precommit-hang. "
                    "Step: commit (pre-commit hook). That commit did not land. Run "
                    "bin/pre-commit-hook by hand in the worktree to find the hanging "
                    "check, then re-run bin/post-plan-now.")
        if res.error_kind == SUBPROCESS_TIMEOUT:
            detail = _flat(res.error) or "a phase-2 subprocess timed out"
            cmd = _cmd_text(res.error_cmd)
            cmd = f" Command: {cmd}." if cmd else ""
            return ("RESULT: post-plan BLOCKED — a phase-2 subprocess hung past its "
                    f"timeout and was killed; ERROR terminal=failed. {detail}.{cmd} "
                    "Find why that step hangs (audit.log names it on the last "
                    "'phase2: starting' line), then re-run bin/post-plan-now.")
        if res.error_kind == "local-gate":
            tail = " ".join(_error_tail(res.error_output_tail or res.error)) or "see gate output"
            cmd = _cmd_text(res.error_cmd)
            detail = f"Command: {cmd}. Error: {tail}" if cmd else tail
            # Never classify on `detail`: _flat truncates at 300 chars. res.error is itself
            # only the 800-char head of the hook output (commit_all keeps detail[:800]) and
            # the hooks echo their guidance line LAST, so a long byte-budget denial reads
            # "unknown" there. _reported_gate_class also consults error_output_tail (the
            # last 4000 chars) for that one class. Reporting only: the remediation branch
            # keeps classifying res.error.
            gate_class = _reported_gate_class(res)
            drafted = (f" The harness drafted {res.adr_path} ({res.adr_draft_model}) "
                       "and the hook still denied; the draft is committed locally on "
                       "the branch for review." if res.adr_drafted else "")
            return (f"RESULT: post-plan BLOCKED — local pre-commit/pre-push gate denied "
                    f"the commit [class={gate_class}]; ERROR terminal=failed, no PR "
                    f"opened. {detail}{drafted} {_gate_remedy(res, gate_class)}")
        if res.error_kind == "llm-usage-limit":
            detail = _flat(res.error or "")
            return (f"RESULT: post-plan BLOCKED — Claude usage limit reached (environmental); "
                    f"ERROR terminal=failed kind=llm-usage-limit. "
                    + (f"{detail} " if detail else "")
                    + "Re-run bin/post-plan-now after the limit resets.")
        if res.error_kind == "llm-auth-expired":
            detail = _flat(res.error or "")
            return (f"RESULT: post-plan BLOCKED — Claude CLI login expired (environmental); "
                    f"ERROR terminal=failed kind=llm-auth-expired. "
                    + (f"{detail} " if detail else "")
                    + "Run `claude` and complete /login, then re-run bin/post-plan-now.")
        if res.error_kind == "usage-pause-unconfirmed":
            detail = _flat(res.error or "")
            return (f"RESULT: post-plan BLOCKED — usage gate paused but the pause marker "
                    f"is missing; ERROR terminal=failed kind=usage-pause-unconfirmed. "
                    + (f"{detail} " if detail else "")
                    + "Re-run bin/post-plan-now after the limit resets.")
        if res.error_kind == "secret-scan":
            return (f"RESULT: post-plan BLOCKED — the secret scan refused a commit; "
                    f"ERROR terminal=failed kind=secret-scan. {_flat(res.error or '')}")
        if res.error_kind == "usage-pause-dirty":
            detail = _flat(res.error or "")
            return (f"RESULT: post-plan BLOCKED — usage gate paused a tooled edit mid-run; "
                    f"ERROR terminal=failed kind=usage-pause-dirty. "
                    + (f"{detail} " if detail else "")
                    + "Inspect `git status` in the worktree, then re-run bin/post-plan-now.")
        if res.error_kind == gitutil.UNCHECKED_HEAD_KIND:
            ev = (res.error or "").removeprefix(f"{res.error_kind}: ")
            evidence = " ".join(_error_tail(ev)) or "no evidence recorded"
            return (f"RESULT: post-plan BLOCKED — a push landed during the branch sync at "
                    f"{_stage_of(res)}, and the folder now holds it unchecked; ERROR "
                    f"terminal=failed kind={res.error_kind}{pr}. {evidence} "
                    f"Read the new commits with `{_unchecked_log_cmd(ev)}`, "
                    "then re-run bin/post-plan-now.")
        if res.error_kind == gitutil.UNCOMMITTED_KIND:
            ev = (res.error or "").removeprefix(f"{res.error_kind}: ")
            evidence = " ".join(_error_tail(ev)) or "no evidence recorded"
            return (f"RESULT: post-plan BLOCKED — uncommitted edits stopped the branch sync "
                    f"at {_stage_of(res)}; ERROR terminal=failed "
                    f"kind={res.error_kind}{pr}. {evidence} "
                    "Run `git status` in the worktree, commit or stash the edits "
                    "(git stash --include-untracked), then re-run bin/post-plan-now.")
        if res.error_kind == gitutil.SYNC_FAILED_KIND:
            ev = (res.error or "").removeprefix(f"{res.error_kind}: ")
            evidence = " ".join(_error_tail(ev)) or "no evidence recorded"
            return (f"RESULT: post-plan BLOCKED — the run could not compare the folder with the "
                    f"moved PR branch, or could not update it, at {_stage_of(res)}; ERROR terminal=failed "
                    f"kind={res.error_kind}{pr}. {evidence} "
                    "Fix that cause, then re-run bin/post-plan-now.")
        if res.error_kind == "remote-head-diverged":
            ev = res.error or ""
            if ev.startswith("remote-head-diverged: "):
                ev = ev[len("remote-head-diverged: "):]
            evidence = " ".join(_error_tail(ev)) or "no evidence recorded"
            cmd = _cmd_text(res.error_cmd)
            cmd_part = f" Command: {cmd}." if cmd else ""
            return (f"RESULT: post-plan BLOCKED — remote head diverged at {_stage_of(res)} "
                    f"(the PR branch changed on GitHub); ERROR terminal=failed "
                    f"kind=remote-head-diverged{pr}.{cmd_part} {evidence} "
                    "Fetch origin and inspect what was pushed, then rebase onto it or "
                    "reset to it, and re-run bin/post-plan-now.")
        # Unknown or None error_kind. Name the stage; say "cause unknown" only when no
        # command failed.
        stage = _stage_of(res)
        tail = " ".join(_error_tail(res.error_output_tail or res.error))
        cmd = _cmd_text(res.error_cmd)
        if cmd:
            return (f"RESULT: post-plan BLOCKED — rc=3 kind={res.error_kind or 'none'} at "
                    f"{stage}; ERROR terminal=failed{pr}. Command: {cmd}. Error: "
                    f"{tail or 'no output captured'} "
                    "Resolve the cause, then re-run bin/post-plan-now.")
        return ("RESULT: post-plan BLOCKED — rc=3 (rebase-conflict, local-gate, or "
                f"llm-usage-limit), cause unknown (stage: {stage}); ERROR terminal=failed, "
                "no PR opened. " + (f"{tail} " if tail else "")
                + "Resolve the cause, then re-run bin/post-plan-now.")
    if res.error_kind in ("push-retry-cap", "lostwork-unproved"):
        cause = ("push retry cap reached (stale lease after 3 attempts)"
                 if res.error_kind == "push-retry-cap"
                 else "lost-work proof failed on re-rebase")
        return (f"RESULT: post-plan BLOCKED — {cause}; ERROR terminal=failed "
                f"kind={res.error_kind}{pr}. {_flat(res.error) or 'no detail'} "
                "Re-run bin/post-plan-now.")
    if res.terminal == TerminalState.FAILED:
        return (f"RESULT: post-plan FAILED — ERROR terminal=failed "
                f"kind={res.error_kind or 'unknown'}: "
                f"{_flat(res.error) or 'no detail'}{pr}")
    if res.terminal == TerminalState.ALREADY_SHIPPED:
        return (f"RESULT: post-plan complete — terminal=already-shipped{pr} "
                "(PR already merged); no action needed.")
    if res.terminal == TerminalState.NOTHING_TO_SHIP:
        return ("RESULT: post-plan complete — nothing to ship "
                "(clean tree, empty diff vs master); no PR opened.")
    if res.terminal == TerminalState.HOLD_REPEAT_DECLINED:
        reason = _flat((res.hold_repeat or {}).get("reason") or "") or "unknown"
        return ("RESULT: post-plan DECLINED — terminal=hold-repeat-declined; "
                f"declined: same hold as last run ({reason}), no tokens spent. "
                "Fix the missing files or re-run bin/post-plan-now --force.")
    if res.thread_rescue:
        outcome = res.thread_rescue.get("outcome") or "unknown"
        return (f"RESULT: post-plan REBASED — terminal=rebased-held{pr}; thread rescue: {outcome}; "
                "rebased only if a push needed it, auto-merge not armed by this run.")
    if res.terminal == TerminalState.REBASED_HELD:
        ro = res.rebase_only or {}
        if ro.get("noop"):
            what = "already up to date with master, nothing pushed"
        elif ro.get("pushed") is False:  # push disabled: the branch moved only locally
            what = "rebased onto origin/master, not pushed"
        else:
            what = "rebased onto origin/master and pushed"
        note = (f"RESULT: post-plan REBASED — terminal=rebased-held{pr}; "
                f"{what}; held for a human (prior hold {_flat(ro.get('hold') or '') or 'unknown'}); "
                "no review run, auto-merge not armed.")
        if res.red_ci_rescue:
            rc = res.red_ci_rescue
            note += f" red-CI rescue: {rc.get('outcome') or 'unknown'}"
            n = len(rc.get("ci_fix_commits") or [])
            if n > 0:
                note += f"; ci-fix pushed {n} unreviewed commits"
            n_local = len(rc.get("ci_fix_local_commits") or [])
            if n_local > 0:
                note += f"; {n_local} ci-fix commits local, not pushed"
            note += "."
        return note

    armed = "armed" if (res.arm and res.arm.armed) else "HELD (human merges)"
    tail = ""
    if res.ci_outcome:
        tail += f" ci={res.ci_outcome}"
    if res.final_pr_state:
        tail += f" pr-state={res.final_pr_state}"
    # Surface auto-resolved files when present
    autoresolved_file = f"/tmp/postplan-conflict-files-{res.slug.replace('/', '-')}-autoresolved.txt"
    if os.path.exists(autoresolved_file):
        try:
            files = [l.strip() for l in open(autoresolved_file).read().splitlines() if l.strip()]
            if files:
                tail += f" auto-resolved conflict in {', '.join(files)}"
        except OSError:
            pass
    tail += _prose_hold_note(res)
    tail += _hold_repeat_note(res)
    return (f"RESULT: post-plan complete — terminal={res.terminal.value} "
            f"auto-merge={armed}{pr}{tail}"
            f"{_hold_reasons_note(res)}")


def _classify_pause(p, llm, res: RunResult, log) -> str:
    """ADR-0143 addendum 2026-10-10: a provable partial edit pauses (75); else dirty (3)."""
    if not p.dirty:
        return "usage-pause"
    if p.prespawn is None or not p.cwd:
        return "usage-pause-dirty"
    ctx, _ = usage_pause.context_from_env()
    if ctx is None:
        return "usage-pause-dirty"
    if not usage_pause.edit_since(p.cwd, p.prespawn):
        log("pause: site cleanup already restored the pre-spawn tree")
        return "usage-pause"
    if getattr(llm, "write_overlap", False):
        log("pause: partial edit not recordable (write-overlap)")
        return "usage-pause-dirty"
    reason = usage_pause.pause_record_write(ctx, p.purpose, p.prespawn, p.cwd)
    if reason == "no-edit":
        return "usage-pause"
    if reason is not None:
        log(f"pause: partial edit not recordable ({reason})")
        return "usage-pause-dirty"
    res.pause_edit_sid = ctx.session_id
    _, rec = usage_pause.pause_record_load(ctx)
    n = len(rec["changed"]) if rec else 0
    log(f"pause: partial edit recorded ({n} paths) for discard on resume")
    return "usage-pause"


def _reconcile_paused_edit(state, res: RunResult, worktree, log) -> None:
    """ADR-0143 addendum 2026-10-10: discard a recorded interrupted edit or fail closed.

    Runs before the first `git add -A`, so an interrupted edit is never staged. Every
    refusal raises usage-pause-dirty (exit 3) and leaves the worktree untouched.
    """
    witness = (state.previous or {}).get("pause_edit_sid")
    if not witness:
        return
    ctx, _ = usage_pause.context_from_env()
    if ctx is None:
        raise HarnessError("usage-pause-dirty",
                           f"resume: interrupted edit from session {witness} but no gate context")
    if witness != ctx.session_id:
        # Keep the witness while that session's record exists, so its own
        # --resume-paused can still discard; with the record gone, drop it.
        other = usage_pause._pause_record_path_for(ctx, witness)
        if other is not None and os.path.exists(other):
            res.pause_edit_sid = witness
        raise HarnessError("usage-pause-dirty",
                           f"resume: interrupted edit belongs to session {witness}; "
                           f"run bin/post-plan-now --resume-paused {witness}")
    status, rec = usage_pause.pause_record_load(ctx)
    if status != "ok":
        raise HarnessError("usage-pause-dirty", f"resume: pause record {status}")
    reason = usage_pause.restore_from_record(worktree, rec, ctx.session_id)
    if reason is not None:
        raise HarnessError("usage-pause-dirty", f"resume: {reason}")
    usage_pause.pause_record_clear(ctx)
    log(f"resume: discarded interrupted edit from {rec['purpose']} "
        f"({len(rec['changed'])} paths)")


def _settle_pause_marker(res: RunResult, rc: int) -> int:
    """Enforce exit 75 <=> S marker on disk. No gate context: rc unchanged."""
    ctx, _ = usage_pause.context_from_env()
    if ctx is None:
        if rc == PAUSE_EXIT:
            res.error_kind = "usage-pause-unconfirmed"
            return 3
        return rc
    if res.error_kind == "usage-pause-dirty":
        usage_pause.marker_clear(ctx)
        return rc
    if rc == PAUSE_EXIT:
        if usage_pause.marker_exists(ctx):
            return rc
        res.error_kind = "usage-pause-unconfirmed"
        return 3
    if usage_pause.marker_exists(ctx):
        usage_pause.marker_clear(ctx)
    return rc


def _note_incomplete_review(res: RunResult, rc: int, gh) -> bool:
    """Leave one PR comment per clean exit whose slim review did not complete.

    Such a run exits 0, so bin/post-plan-now posts no failure comment, and the sticky is
    edited in place. Without this line nothing on the PR counts the repeats.
    bin/pr-next-step reads it. A failed run is skipped: its failure comment counts it."""
    why = (res.slim_review or {}).get("degraded")
    if rc != 0 or not why or not res.pr_number:
        return False
    heads = (res.ci_head, res.slim_review.get("head"))
    head = next((h for h in heads if h and re.fullmatch(r"[0-9a-f]{40}", h)), "unknown")
    reason = " ".join(public_cut.mask(str(why)).split()).replace("<!--", "").replace("-->", "")[:200]
    try:
        gh.post_incomplete_review(
            res.pr_number, f"<!-- slim-review-incomplete: v1 head={head} -->\n"
                           f"The slim review did not complete on this run: {reason}")
    except Exception as exc:  # noqa: BLE001 - a lost note must not fail a finished run
        print(f"slim-review: incomplete note not posted ({type(exc).__name__})", file=sys.stderr)
        return False
    return True


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--mode", choices=["replay", "isolated", "prefire-review"], default="replay")
    ap.add_argument("--dispositions", help="prefire-review only: JSON list of "
                                           "{path, line, action: fixed|declined, reason}")
    ap.add_argument("--fixture", help="fixture.json path (replay mode)")
    ap.add_argument("--worktree", help="git worktree path (isolated mode)")
    ap.add_argument("--out", default="out/run")
    ap.add_argument("--canned", help="canned LLM responses JSON (offline dry-run)")
    ap.add_argument("--interactive", action="store_true",
                    help="headless=False (golden condition 5 warns instead of blocking)")
    ap.add_argument("--live", action="store_true",
                    help="INSTALLED mode (isolated only): push to origin, execute "
                         "allowlisted gh mutations, watch CI")
    ap.add_argument("--plan", help="explicit plan file path (isolated only): overrides "
                                   "slug-derived variant selection")
    ap.add_argument("--rebase-only", action="store_true",
                    help="rebase-only mode (live only): when the last hold is a subset of "
                         "{3,7,8} (plus 12 or 18 with their owner-only kind) and the plan, "
                         "diff and harness are unchanged since that hold, rebase onto "
                         "origin/master, push, and stop before review; otherwise run normally")
    ap.add_argument("--red-ci-rescue", action="store_true",
                    help="red-CI rescue (live only): when the last hold is owner-only or "
                         "human-only and its fingerprint matches, rebase and push, wait for "
                         "CI to settle, and run ci-fix alone on a red check other than "
                         "human-signoff; never review, never arm; otherwise run normally")
    ap.add_argument("--thread-rescue", action="store_true",
                    help="thread rescue (live only): run Phase 4.5 thread ingestion alone on an "
                         "armed PR, hold important declines open, disarm before any push, rerun "
                         "the slim seat on a pushed fix and start "
                         "/pr-review; never arms")
    ap.add_argument("--review-done-settle", type=int, metavar="PR",
                    help="the /pr-review runner tail: write the fallback review-done "
                         "marker, then arm, keep waiting, or disarm PR; prints one line")
    ap.add_argument("--review-rc", type=int,
                    help="--review-done-settle only: the /pr-review run's exit code")
    ap.add_argument("--review-head", default="",
                    help="--review-done-settle only: the 40-hex head the review started on")
    ap.add_argument("--review-prior", action="store_true",
                    help="--review-done-settle only: the runner skipped the review on a "
                         "head-keyed prior review")
    args = ap.parse_args()
    if args.thread_rescue and (args.rebase_only or args.red_ci_rescue):
        ap.error("--thread-rescue cannot be combined with --rebase-only or --red-ci-rescue")
    if args.review_done_settle is None:
        if args.review_rc is not None or args.review_head or args.review_prior:
            ap.error("--review-rc, --review-head and --review-prior need --review-done-settle")
    else:
        if args.review_done_settle < 1:
            ap.error("--review-done-settle needs a PR number >= 1")
        if args.review_rc is None:
            ap.error("--review-done-settle needs --review-rc")
        if args.review_head and not re.fullmatch(r"[0-9a-f]{40}", args.review_head):
            ap.error("--review-head must be empty or 40 lowercase hex")
        settle_out = tempfile.mkdtemp(prefix="review-done-settle-")
        gh = LiveGh(settle_out, os.getcwd(), "")
        print(_review_done_settle(gh, args.review_done_settle, rc=args.review_rc,
                                  head=args.review_head, prior=args.review_prior,
                                  log=lambda m: print(m, file=sys.stderr)))
        return 0
    if args.mode == "prefire-review":
        print("prefire-review: review fan-out removed; no record", file=sys.stderr)
        return 3
    if args.live and args.mode != "isolated":
        ap.error("--live is only valid with --mode isolated")
    if args.plan and args.mode != "isolated":
        ap.error("--plan is only valid with --mode isolated")
    if args.rebase_only and not args.live:
        ap.error("--rebase-only is only valid with --live")
    if args.red_ci_rescue and not args.live:
        ap.error("--red-ci-rescue is only valid with --live")
    if args.thread_rescue and not args.live:
        ap.error("--thread-rescue is only valid with --live")
    if args.red_ci_rescue and args.rebase_only:
        ap.error("--red-ci-rescue and --rebase-only are mutually exclusive")

    fixture = None
    if args.mode == "replay":
        if not args.fixture:
            ap.error("--fixture required in replay mode")
        with open(args.fixture) as fh:
            fixture = json.load(fh)
    elif not args.worktree:
        ap.error("--worktree required in isolated mode")

    _claim_log_path()
    _install_sigterm_handler()
    ledger = UsageLedger()
    if args.canned:
        with open(args.canned) as fh:
            llm = FixtureLlm(ledger, json.load(fh))
    else:
        llm = ClaudeCli(ledger, out_dir=args.out)

    res = run(fixture, args.out, llm, mode=args.mode, worktree=args.worktree,
              headless=not args.interactive, live=args.live, explicit_path=args.plan,
              rebase_only=args.rebase_only, red_ci_rescue=args.red_ci_rescue,
              thread_rescue=args.thread_rescue)
    t = ledger.totals()
    rc = exit_code_for(res)
    rc = _settle_pause_marker(res, rc)
    if args.live:
        _note_incomplete_review(res, rc, LiveGh(args.out, args.worktree, ""))
    if rc != PAUSE_EXIT:
        usage_pause.ledger_clear()
    # First harness line (the launcher may write a `started` line above it), so
    # bin/watch-run can terminate on it without waiting for the launchd label to disappear.
    print(verdict_line(res, rc, _pull_url_base(args.worktree)))
    write_blocked_ship(args.out, res, rc, args.worktree)
    print(f"terminal={res.terminal.value} phase5={res.phase5} "
          f"armed={bool(res.arm and res.arm.armed)}")
    print(f"llm: {t['llm_invocations']} calls, {t['gross_tokens']} gross tok, "
          f"{t['non_cached_tokens']} non-cached tok, ${t['cost_usd']}, {t['wall_seconds']}s")
    print(f"outputs: {args.out}/result.json, {args.out}/audit.log, {args.out}/actions.jsonl")
    print(f"usage-gate: {'on' if usage_pause.context_from_env()[0] else 'off'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

#!/usr/bin/env python3
"""Compiled post-plan runner — the phase sequencer.

Code owns: sequencing, classification, conformance, verification aggregation,
all fifteen arming conditions, numbered 1–15 as in the skill ((11) unresolved review-thread
findings via bin/lib/pr-armable.sh, (12) the Phase 5.5 plan-fidelity verdict, (13) the
plan-slug-drift hold, (14) the conflict-resolved flag, (15) already-red CI checks), the Phase 5.5 sticky verdict comment, the review-owed decision that follows it,
CI-watch interpretation, terminal states,
side-effect gating, and the audit log. Bounded LLM calls own: PR copy, review/security
judgment, finding scoring, plan-blind manual-step classification, and the add-only
safety verdict.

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
import concurrent.futures
import dataclasses
import datetime
import hashlib
import json
import os
import re
import shlex
import subprocess
import sys
import time
import traceback
from collections.abc import Callable
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
HARNESS_ROOT = os.path.dirname(os.path.abspath(__file__))

from harness import (adr_draft, body_numbers, cifix, cifix_ship, ciwatch, conformance, conformance_fix, fidelity, fidelity_evidence, fix_round,gatefix, gitutil, heldmarker, history_shape, holdrepeat, how_to_revert, llm_calls,
                     manual_rows, manual_testing, metafix, nit_round, outcome_log, outofscope, prosefix, rebase_cause, rules_budget_carveout,
                     reviewcache, same_run_threads, schemas, scope_conformance, statefile, usage_pause)
from harness import fidelity_delta
from harness import conflict, conflict_report, fidelity_filefix
from harness import armable as _armable_mod
from harness import approval_ledger
from harness import approval_carry
from harness import approved_diff
from harness import sql_equivalence
from harness import trace_pinned
from harness import parity_lane
from harness.prefire_review import MAX_PREFIRE_RUNS
from harness.armable import (AGGREGATOR_CONTEXT, ArmInputs, conflict_flag_path, conflict_verdict_for, evaluate,
                             manual_testing_clearance, meta_checks_clearance, meta_checks_flag_path,
                             resolve_owner_approval, select_fidelity_verdict, split_docs_refresh_rules_diffs)

# Directory of the pre-push meta-checks flag. Module-level so tests monkeypatch it
# (`monkeypatch.setattr(runner, "META_CHECKS_TMP_DIR", str(tmp_path))`) and never
# read or delete the real /tmp flag. Not an env var on purpose: nothing outside the
# test suite should be able to redirect where condition (16) looks.
META_CHECKS_TMP_DIR = "/tmp"
from harness.classify import (BACKLOG_REPO, render_merge_digest,
                              strip_runner_blocks, upsert_merge_digest,
                              MANUAL_TESTING_SENTINEL, MANUAL_TESTING_SENTINEL_STATIC,
                              render_after_merge_block, upsert_after_merge,
                              backlog_closes_mismatch, classify, files_from_diff,
                              modified_files_from_diff,
                              name_status_text, normalize_backlog_closes, numstat_text,
                              qualify_backlog_refs,
                              render_gate_fix,
                              render_residual_phases,
                              extract_scope_reasons, numstat_counts,
                              render_scope_notes,
                              restore_manual_testing_section, strip_change_blocks,
                              strip_manual_testing_section,
                              upsert_plan_checks, extract_plan_checks, upsert_gate_fix,
                              upsert_hold_notice, upsert_residual_phases,
                              upsert_scope_notes)
from harness.gate_backtest import upsert_gate_backtest
from harness import merge_danger
from harness import savedline
from harness import plan_hold_label
from harness.merge_danger import parse_merge_danger, render_merge_danger
from harness import removed_guards
from harness import removed_guard_fix
from harness import owner_intent
from harness import second_review
from harness import unplanned_scope
from harness.gate_backtest_replay import gate_backtest_result
from harness import planfile
from harness.planfile import locate_plan
from harness.adaptations import audit_lines_for_adaptations
from harness import snapshot_regen
from harness.review import ReviewPhase, _is_fix_title, gates_for as review_gates_for
from harness import prefire_review
from harness import review_depth
from harness import baseline_guard
from harness.state import (PRECOMMIT_HANG, SUBPROCESS_TIMEOUT, HarnessError, RunResult, TerminalState,
                           PlanInfo, UsageLedger)
from harness.thread_ingestion import run_thread_ingestion
from harness.adapters.ghad import LiveGh, RecordingGh
from harness.adapters.gitad import (LiveGit, MASTER_REVIEW_BASE, ReplayGit, classify_local_gate_denial,
                                    is_stale_base, is_stale_lease)
from harness.adapters.llm import ClaudeCli, FixtureLlm, TOOLED_TIMEOUT, reap_live_groups
from harness.adapters.probe import FixtureProbe, LiveProbe
from harness.adapters.verify import LiveVerify, ReplayVerify, aggregate, fail_log_lines, timing_log_line, tracks_log_line

# ── SIGTERM handler — abort any in-progress rebase before the process dies ───
_active_git: "LiveGit | None" = None  # set once in run() for the isolated/live path
_active_audit: "list[str] | None" = None  # the live run's audit list; read by the SIGTERM handler
# Set while the red-CI rescue's ci-fix runs: os._exit skips its `finally`.
_active_rescue_cleanup: "Callable[[], None] | None" = None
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
        try:
            reap_live_groups()
        except Exception:
            pass
        git = _active_git
        if git is not None:
            try:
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
            log(f"phase6 recheck: row {n} held via {argv} ({detail[:80]})")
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
    res.error_cmd = _redact(e.cmd) or None
    res.error_output_tail = _redact(e.output) or None



def _clear_meta_flag_after_fix_round(fr: dict, git, res, log) -> bool:
    """Drop the pre-push meta-check flag once an accepted, pushed round carried a cleared fix."""
    if fr.get("status") != "accepted" or (fr.get("meta") or {}).get("verdict") != "cleared":
        return False
    meta_flag = meta_checks_flag_path(git.branch(), META_CHECKS_TMP_DIR)
    try:
        os.unlink(meta_flag)
    except FileNotFoundError:
        pass
    res.meta_check_failures = []
    res.meta_checks_ok = True
    log("fix-round: pre-push meta-check flag cleared (meta-fix re-run passed)")
    return True


def _fix_round_conflict_rereview(llm, git):
    """Re-ask a conflict review that gave no verdict. None for any other stored verdict."""
    if not isinstance(git, LiveGit) or conflict_verdict_for(git.branch()) != conflict.VERDICT_ABSENT:
        return None
    return conflict.rereview_absent(llm, git._run, worktree=git.worktree,
                                    key=git.branch().translate(str.maketrans("/:", "--")))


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
        red_ci_rescue: bool = False) -> RunResult:
    """One pass, plus at most one re-run when a merged stacked child PR moved the
    branch after review. The re-run repeats review, CI and every arming condition
    on the adopted tree; a second move there fails closed as remote-head-diverged."""
    kw = dict(mode=mode, worktree=worktree, headless=headless, plans_dir=plans_dir,
              live=live, explicit_path=explicit_path, probe=probe,
              state_dir=state_dir, rebase_only=rebase_only, red_ci_rescue=red_ci_rescue)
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
        plan = locate_plan(slug, plans_dir=plans_dir, explicit_path=explicit_path)

    res = RunResult(terminal=TerminalState.FAILED, slug=slug, plan=plan,
                    ledger=ledger, audit=audit)
    if live:
        git.before_push = _before_push_guard(gh, git, log, res, worktree=worktree)
    global _active_audit
    _active_audit = audit
    res.fired_by = _fired_by()
    log(f"postplan: fired-by={res.fired_by}")
    state = statefile.StateFile(os.path.join(_state_dir(out_dir, live, state_dir), statefile.safe_slug(slug) + ".json"), slug, git, out_dir, log)
    log(f"phase1 plan: found={plan.found} auto_merge_false={plan.auto_merge_false} "
        f"auto_merge_value={getattr(plan, 'auto_merge_value', None)!r} "
        f"matrix={plan.has_matrix} critical_files={len(plan.critical_files)} "
        f"slug_drift={plan.slug_drift or '-'} plan_source={plan.plan_source or '-'}")

    bg_ci = None       # background CI watch handle; reaped in the finally below
    join_review = None # set once Phase 4 is launched; the finally below drains it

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
                return _rebase_only(res, git, ro_pr, ro_hold, worktree, diff, log, out_dir,
                                    slug=slug, live=live, state_dir=state_dir, plan=plan, gh=gh)

        if red_ci_rescue:
            ok, why, rc_pr, rc_hold, _rc_fp = _red_ci_rescue_gate(
                git, gh, slug, worktree, out_dir, live, state_dir, mode, log, plan)
            if ok:
                return _red_ci_rescue(res, git, gh, llm, rc_pr, rc_hold, worktree, diff,
                                      log, out_dir, slug=slug, live=live,
                                      state_dir=state_dir, plan=plan, mode=mode,
                                      fixture=fixture, run_started=run_started)

        if _early_hold_repeat(res, plan, conf_files, slug, out_dir, live, state_dir, log,
                              diff_body=diff, worktree=worktree):
            return _finish(res, out_dir)

        phase2_merge_danger = None   # MergeDanger this run's Phase 2 injected; None on the clean-tree rerun
        copy, copy_degraded = _pr_copy(llm, git, gh, fixture, slug, cls, plan, log,
                                       files=files, diff_body=diff)
        summary, stripped = strip_manual_testing_section(copy["summary_md"])
        if stripped:
            copy["summary_md"] = summary
            log("phase2: stripped model-authored Manual Testing section from PR copy")
        copy["summary_md"], qualified = qualify_backlog_refs(copy["summary_md"])
        if qualified:
            log(f"phase2: qualified {qualified} bare backlog ref(s) as {BACKLOG_REPO}#N")
        copy["commit_subject"] = schemas.coerce_commit_subject(copy["commit_subject"], cls)
        merge_danger_degraded = False
        check = _mechanical_body_pass(git, gh, copy, copy_degraded, log, worktree=worktree)
        if copy["summary_md"] and check.get("corrected_body"):
            copy["summary_md"] = check["corrected_body"]
        _inject_residual_phases(copy, plan, conf_files, log)
        log("phase2: starting scope check")
        _inject_scope_notes(copy, plan, files, diff, copy["summary_md"], log)
        _inject_removed_guards(copy, plan, diff, worktree, log)
        _md_sd = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
        if _inject_merge_danger(copy, worktree, diff, log, state_dir=_md_sd, slug=slug):
            merge_danger_degraded = True
        phase2_merge_danger = _phase2_merge_danger_of(copy["summary_md"])
        _inject_how_to_revert(copy, diff, log)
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
        if live and gh.pr_exists():
            _approved_diff_check(gh, git, log, res, worktree=worktree, pr=gh.pr_number(),
                                 context="after the Phase 2 merge", may_carry=True)
        if gh.pr_exists():
            pr = gh.pr_number()
            log(f"phase2: PR #{pr} exists — updated head to {sha or '(clean)'}")
        else:
            create_body = copy["summary_md"] or ""
            create_body = _apply_backlog_closes(create_body, plan, log)
            create_body = _upsert_no_adr_markers(create_body, plan)
            _owner = "" if plan.found else owner_intent.pr_section(res.slug)
            create_body = owner_intent.upsert_owner_request(create_body, _owner)
            create_body = upsert_gate_fix(create_body, render_gate_fix(res.gate_fix))
            # A stacked branch opens against its declared parent, so its diff stays its own.
            pr_base = _merge_target(git).removeprefix("origin/")
            pr = gh.pr_create(copy["title"], create_body, pr_base)
            log(f"phase2: pr_create intent recorded (title={copy['title']!r})")
        res.pr_number = pr
        state.checkpoint("pr-open", res)
        if live:
            plan_hold_label.sync(gh, pr, plan, log)
        if live and pr and sha:
            bg_ci = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                                   verify_head=True)
            if bg_ci is not None and getattr(bg_ci, "status", "") == "diverged":
                log(f"phase2: ERROR remote head {bg_ci.remote_sha[:8]} diverged from "
                    f"pushed {sha[:8]} with different content; failing closed")
                raise HarnessError("remote-head-diverged", bg_ci.evidence)
            if bg_ci is not None and getattr(bg_ci, "sha", sha) != sha:
                log(f"phase2: remote head moved to {bg_ci.sha[:8]} (tree-equivalent); "
                    "worktree synced, CI watch re-keyed")
                sha = bg_ci.sha
            if bg_ci is not None:
                log(f"phase2: background CI watch started for {sha[:8]} "
                    f"-> {os.path.basename(bg_ci.path)}")
        _post_status_label(gh, pr)
        meta = gh.pr_meta() or {"number": pr, "title": copy["title"], "body": copy["summary_md"]}

        # ---- Phase 4: review + security (gated bounded calls) ---------
        # Runs in the background through Phase 5 → 5.0 → 6; joined before Phase 5.5
        # builds its fidelity packet so phase4b_ran is truthful. Only the LLM calls and
        # the PR posts run on the
        # worker: log(), state.checkpoint() and the pr-copy degradation merge stay on
        # this thread, in _join_review, so audit.log and the state file keep their serial
        # order. The join happens before anything moves the head (fidelity remediation),
        # so the review still posts against the head it read.
        # Phase 4.5 snapshot: thread ids that exist BEFORE this run posts anything.
        # Taken before the review worker is submitted, so nothing this run posts can
        # enter it. Empty on any failure = Phase 4.5 acts on nothing.
        cycle_since = outcome_log.now_stamp()  # outcome events at or after this belong to this run
        t_snap = time.monotonic()
        pre_posting_ids = gh.pr_thread_ids(pr)
        log(f"phase4.5 snapshot: {len(pre_posting_ids)} pre-existing thread(s) "
            f"in {time.monotonic() - t_snap:.2f}s")

        # ---- Phase 4.5: pre-existing trusted review threads --------------
        # Runs before the review worker starts, so a fix commit can never move the head
        # under the worker's posts, and Phase 4, 5, 5.0 and 5.5 all read the fixed tree.
        # Never blocks the run: only gate-path-edit, push-failed and remote-unreachable propagate.
        cache_key = None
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
        # ---- Phase 5.0-pre: write plan-promised tests/files Phase 5.0 would report MISSING ----
        # Before the review worker starts, so a fix commit never moves the head under its
        # posts and the cache key hashes the fixed diff. No handoff marker here: only the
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
        # Review cache key, taken after Phase 4.5 so it hashes the diff the review reads.
        cache_dir = _state_dir(out_dir, live, state_dir)
        review = _review_base(git, log, "phase5.5")
        cache_key, cache_files = _review_cache_context(git, worktree, _master_sha(worktree), meta, plan,
                                                       HARNESS_ROOT, log,
                                                       diff=None if review.parent is None
                                                       else git.diff_vs_base(review.ref))
        cache_rec = reviewcache.load_record(cache_dir, slug)
        if cache_rec is not None and not reviewcache.pr_matches(cache_rec, pr):
            log(f"reviewcache: record belongs to PR {cache_rec.get('pr_number')}, not {pr}; ignored")
            cache_rec = None
        if live:
            res.run_id = os.path.basename(os.path.normpath(out_dir))
        log(f"reviewcache: key diff={cache_key['diff_id'][:12] or '-'} review={cache_key['review_version'][:12] or '-'} "
            f"fidelity={cache_key['fidelity_version'][:12] or '-'} "
            f"files={len(cache_files)} prior={'hit' if cache_rec and reviewcache.key_matches(cache_rec, cache_key) else 'miss'}")
        conflict_only = False
        if cache_rec is not None and not reviewcache.key_matches(cache_rec, cache_key):
            conflict_only = _conflict_only_proof(git, cache_rec, cache_key, cache_files, log)
        review_pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
        review_phase = _review_phase_for(llm, gh, copy, meta, log, worktree=worktree)
        cur_gates = review_phase.gates(cls) if cache_rec is not None else None
        restored = None
        key_hit = cache_rec is not None and reviewcache.key_matches(cache_rec, cache_key)
        if key_hit or conflict_only:
            restored = reviewcache.restore_review(cache_rec.get("review"), cur_gates)
        interdiff = None if (restored is not None or key_hit) else \
            _interdiff_eligibility(cache_rec, cache_key, cache_files, cur_gates, cls)
        restored, interdiff = _review_reuse(restored, interdiff, stacked_restarts)
        carried = None
        if restored is None and interdiff is None:  # carry-after-cache
            carried, carry_run_id = _prefire_carry(cache_dir, slug, cache_key, review, review_phase, cls, meta, log, git)
        if carried is not None:
            log(f"prefire-carry: review carried from pre-fire run {carry_run_id} ({len(carried[0])} findings); posting")
            res.prefire_carry = carry_run_id  # carry-attribution

            def _carry_post(carried=carried):
                review_phase.post_results(meta, carried[0], bool(carried[1]["security"]), [])  # carry-post
                prefire_review.consume(cache_dir, slug)  # carry-consume
                return carried
            review_future = review_pool.submit(_carry_post)
        elif restored is not None:
            res.reused_from["review"] = cache_rec["review"].get("run_id") or cache_rec["run_id"]
            log(f"reviewcache: review reused from {res.reused_from['review']} "
                + ("(conflict-only delta) " if conflict_only and not key_hit else "")
                + f"({len(restored[0])} findings, no LLM calls, nothing posted)")
            review_future = review_pool.submit(lambda: restored)
        elif interdiff is not None:
            delta, prior = interdiff
            keep_f, keep_s = reviewcache.reusable_by_path(prior[0], prior[2], delta, set(cache_files))
            res.reused_from["review"] = cache_rec["review"].get("run_id") or cache_rec["run_id"]
            res.review_delta = sorted(delta)
            review_future = review_pool.submit(_interdiff_review, review_phase, meta, cls, plan,
                                               delta, keep_f, keep_s, log)
        else:
            if cache_rec is not None:
                log("reviewcache: review miss (" + (
                    "key changed" if not key_hit else "arm unusable") + "); full review")
            review_future = review_pool.submit(review_phase.run, meta, cls, plan)
        review_pool.shutdown(wait=False)
        review_joined = []

        def _join_review() -> None:
            if review_joined:
                return
            review_joined.append(True)
            findings, gates, scored, degraded_agents = review_future.result()
            # A degraded pr-copy joins the same list: the PR then carries the "Review
            # Unavailable" note, the terminal is DEGRADED, and arming is off — the title a
            # human must sanity-check was never model-reviewed.
            if copy_degraded:
                degraded_agents = list(degraded_agents) + [schemas.PR_COPY_PURPOSE]
            if merge_danger_degraded:
                degraded_agents = list(degraded_agents) + ["merge-danger"]
            res.findings = findings
            res.scored_findings = scored
            res.degraded_agents = degraded_agents
            code_review_purposes = {"review-agent-a", "review-agent-d"}
            expected_code = [p for p in ("review-agent-a", "review-agent-d")
                             if gates.get({"review-agent-a": "A", "review-agent-d": "D"}[p])]
            code_degraded = [p for p in degraded_agents if p in code_review_purposes]
            res.phase4b_code_ran = bool(expected_code) and len(code_degraded) < len(expected_code)
            res.phase4b_reviewed_head = meta.get("headRefOid") or ""
            state.checkpoint("review", res, review_gates=gates, reviewed_head=meta.get("headRefOid") or "")
            log(f"phase4 gates={ {k: v for k, v in gates.items()} } findings: raw={len(scored)} surviving={len(findings)} scores={[s['score'] for s in scored]}")
            if degraded_agents:
                log(f"phase4 DEGRADED: unparseable review output from {', '.join(degraded_agents)}")
        join_review = _join_review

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
        clearance = manual_testing_clearance(body)
        if clearance == "UNKNOWN":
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
        else:
            log(f"phase6: PR body already carries clearance state {clearance}")
        # Hold notice: carries only the plan's Decision paragraph(s) and is
        # positioned ahead of `## Manual Testing` — appending it after would
        # truncate manual_testing_clearance's scan window. The order of upserts
        # that follows (strip_change_blocks, gate_backtest) and the
        # single pr_edit_body call are unchanged.
        body = upsert_hold_notice(body, plan.hold_justification)
        # Every pass (idempotent), so a fixer rewrite or an older body is repaired;
        # outside the clearance == "UNKNOWN" branch on purpose.
        body = upsert_after_merge(
            body, render_after_merge_block(
                plan.post_merge_rows,
                steps_dir=os.path.join(worktree or ".", "bin", "post-merge-steps")) if plan.found else "")
        # Remove files-changed/tests-changed blocks left by older harness runs.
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

        # ---- Phase 5.5: plan-intent fidelity review --------------------
        # Pinned BEFORE the call: condition (12) compares the tree the reviewer saw
        # against HEAD at arming time, so capturing it after would always match.
        master_sha = _master_sha(worktree)
        reviewed_tree = git.head_tree()
        review_diff = diff if review.parent is None else git.diff_vs_base(review.ref)
        _run_fidelity(llm, out_dir, worktree, git, gh, plan, review_diff, body, pr, master_sha,
                      reviewed_tree, live, log, res, before_remediation=_join_review,
                      unresolved_conformance=res.unresolved_conformance,
                      meta_check_failures=res.meta_check_failures,
                      scored_findings=res.scored_findings,
                      cache_rec=cache_rec, cache_version=cache_key["fidelity_version"],
                      conflict_only=conflict_only,
                      state_dir=_state_dir(out_dir, live, state_dir), slug=slug,
                      packet_diff=_fidelity_packet_diff(git, review, review_diff),
                      body_hash=reviewcache.body_hash_of(copy["summary_md"]))
        _join_review()
        # A remediation loop moved the head, up to MAX_FIDELITY_ROUNDS times. Phase 7
        # must watch CI for the last commit, which is what remediation_sha aliases after
        # the loop. A body-only round moved no head, so it never replaces sha.
        if rsha := _last_remediation_commit(res.fidelity):
            sha = rsha
            # Phase 5.0 re-run: the loop above moved the head, so the diff the first
            # pass saw is stale. A remediation that authored the planned file must
            # clear condition (3) on the SAME run, or the hold never releases.
            # Unconditional re-run is avoided on purpose: two extra git calls on every
            # clean run buy nothing, and the gate is "did the tree change", not "did
            # remediation run".
            files = git.changed_files()
            conf_files = git.conformance_files()
            diff = git.diff_vs_base()
            resolutions = {}
            unresolved = conformance.check(plan, conf_files, diff, phase5_status=phase5,
                                           resolutions=resolutions,
                                           pr_body=gh.pr_body() or body,
                                           read_file=git.read_worktree_file)
            res.unresolved_conformance = unresolved
            _write_conformance_handoff(out_dir, unresolved)
            log(f"phase5.0 conformance (post-remediation): {unresolved or 'clean'}"
                + (f" resolved={resolutions}" if resolutions else ""))

        # ---- Phase 4.5b: this run's own review threads -----------------
        # They exist only after the join above. One round: fix-or-decline, then a
        # delta re-review whose new findings stay open under condition (11).
        def _delta_review(delta):
            nonlocal cls, meta, cache_key, cache_files
            n, cls, meta, cache_key, cache_files = _same_run_delta_review(
                review_phase, meta, cls, plan, git, gh, res, delta, worktree, master_sha, log)
            return n
        head_before_45b = git.head()
        sr = same_run_threads.run_same_run_pass(
            gh, llm, git, worktree or ".", pr, pre_posting_ids, out_dir, log,
            commit=lambda msg: _commit_with_gate_fix(
                git, worktree, msg, log, phase="phase4.5b", llm=llm, res=res, ledger=True),
            push=lambda: _push_with_gate_fix(git, log, "phase4.5b", llm=llm,
                                             worktree=worktree, out_dir=out_dir,
                                             res=res, gh=gh,
                                             pr=(pr if isinstance(git, LiveGit) else None)),
            outcome_log_path=os.path.join(_state_dir(out_dir, live, state_dir), outcome_log.LOG_BASENAME),
            review_delta=_delta_review)
        if sr.get("found") or sr.get("error"):
            res.thread_ingestion["same_run"] = sr
        # Cycle marker: a run that logged no phase4.5 outcome still counts as one review cycle.
        outcome_log.record_cycle_marker(
            os.path.join(_state_dir(out_dir, live, state_dir), outcome_log.LOG_BASENAME),
            pr, cycle_since, log, pipeline="harness")
        res.findings, res.scored_findings = same_run_threads.prune_findings(
            res.findings, res.scored_findings, same_run_threads.dispositioned_keys(sr))
        res.degraded_agents = list(res.degraded_agents) + [
            p for p in same_run_threads.delta_degraded(sr) if p not in res.degraded_agents]
        if git.head() != head_before_45b:
            sha = git.head()
            files = git.changed_files()
            conf_files = git.conformance_files()
            diff = git.diff_vs_base()
            resolutions = {}
            unresolved = conformance.check(plan, conf_files, diff, phase5_status=phase5,
                                           resolutions=resolutions,
                                           pr_body=gh.pr_body() or body,
                                           read_file=git.read_worktree_file)
            res.unresolved_conformance = unresolved
            _write_conformance_handoff(out_dir, unresolved)
            log(f"phase5.0 conformance (post-same-run-fix): {unresolved or 'clean'}"
                + (f" resolved={resolutions}" if resolutions else ""))
            _repin_fidelity_after_same_run(llm, git, gh, out_dir, worktree, plan, master_sha,
                                           body, pr, sha, res, log)

        def _evaluate_arm(log_suffix=""):
            # Phases 6.7..6.5 as one re-callable unit: the fix round re-runs it on the new head,
            # so every arming input is re-read exactly as the first evaluation read it.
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
            _arm_body = gh.pr_body() or body
            if live and pr:
                _md_sd = _state_dir(out_dir, live, state_dir) if (live or state_dir is not None) else None
                _arm_body = _retry_merge_danger(gh, pr, _arm_body, phase2_merge_danger, worktree,
                                                git.diff_vs_base(), log, res,
                                                state_dir=_md_sd, slug=slug)
            # Condition (20): rerun the detector on the realized diff so a body without the
            # Removed guards block (or a hand-edited one) cannot release the hold.
            _rg_holds = _removed_guards_holds(worktree, git.diff_vs_base(), plan, _arm_body)
            _owner_approval = resolve_owner_approval(
                gh, git, pr, gh.pr_labels(), worktree,
                bool(plan.auto_merge_false
                     or getattr(plan, "auto_merge_value", None) == "false"),
                branch=git.branch())
            inputs = ArmInputs(
                pr_body=_arm_body, pr_title=meta.get("title", copy["title"]),
                pr_labels=gh.pr_labels(), classification=cls, findings=res.findings,
                ui_paths=git.conformance_files(),
                docs_refresh_rules_diffs=split_docs_refresh_rules_diffs(git.diff_vs_base(), cls.files),
                unresolved_conformance=unresolved, phase5_status=phase5,
                exec_mutations_holding=(),
                exec_mutations_tree_suspect=False,
                plan_checks_holding=plan_checks_holding,
                conformance_fix_note=conformance_fix.hold_note(res.conformance_fix),
                plan_auto_merge_false=plan.auto_merge_false, headless=headless,
                plan_auto_merge_value=getattr(plan, "auto_merge_value", None),
                owner_approval=_owner_approval,
                plan_hold_triggers=getattr(plan, "hold_triggers", ()),
                sql_equivalence_evidence=sql_equivalence.arm_input_value(
                    getattr(plan, "hold_triggers", ()), worktree, git.branch(), cls.files),
                # conformance_files() lists both sides of a rename, so each must pass the allowlist.
                trace_pinned_evidence=trace_pinned.arm_input_value(
                    getattr(plan, "hold_triggers", ()), worktree, git.branch(),
                    git.conformance_files()),
                parity_lane=parity_lane.arm_input_value(worktree, git.branch(), git.conformance_files),
                fidelity_gate_edit_only=second_review.selected_gate_edit_only(
                    res.fidelity or {}, pr, git.head_tree()),
                fidelity_blocking_findings=second_review.selected_blocking_findings(
                    res.fidelity or {}, pr, git.head_tree()),
                branch=git.branch(),
                dep_state_lookup=lambda n: gh.pr_state(n),
                # Phase 5.5 above produced these. None means INDETERMINATE (the reviewer
                # degraded or was not run), which holds condition (12) — it is never
                # silently promoted to a verdict word.
                # verdict 1, deliberately NOT the collapsed return value: select_fidelity_verdict
                # is what combines the two, and it tree-gates verdict 2. Passing the collapsed
                # value here would let an untethered verdict 2 satisfy condition (12) on its own.
                fidelity_verdict=res.fidelity.get("verdict_1"),
                fidelity_verdict_2=res.fidelity.get("verdict_2"),
                fidelity_tree_2=res.fidelity.get("reviewed_tree_2"),
                current_tree=git.head_tree(),   # read here, after every commit this run makes
                unresolved_findings=gh.unresolved_findings(pr) if live else [],
                conflict_resolved=(os.path.exists(conflict_flag_path(git.branch())) if live
                                   else bool((fixture or {}).get("conflict_resolved", False))),
                conflict_verdict=(conflict_verdict_for(git.branch()) if live
                                  else (fixture or {}).get("conflict_verdict")),
                degraded_agents=res.degraded_agents,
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
                removed_guards_holds=_rg_holds,
                reviewer_arming_holds=fidelity.reviewer_arming_holds(
                    (res.fidelity or {}).get(fidelity.SHADOW_KEY), git.conformance_files(),
                    git.diff_vs_base(), log,
                    review_inputs=_landed_later_review_inputs(git, review, log),
                ) + _reok_holds(res),
            )
            if not live and (fixture or {}).get("current_tree"):
                # replay-only seam, the checks_outcome pattern: live mode never reads it
                inputs.current_tree = fixture["current_tree"]
            if not live and (fixture or {}).get("red_ci_checks") is not None:
                # replay-only seam for condition (15): live mode never reads this path
                inputs.failed_checks = sorted(set((fixture or {}).get("red_ci_checks") or []))
            _apply_kept_downgrade(inputs, res, git, gh, worktree, plan, master_sha, pr, log)
            # Before the preview, so a cleared PR still reaches the add-only safety verdict.
            inputs = second_review.review_pass(inputs, pr, git.head_tree, git.diff_vs_base, plan,
                                               log, second_review.spawner(llm, worktree))
            preview = evaluate(inputs)
            if not preview.holds:
                # only spend the add-only safety verdict when deterministic checks pass
                verdict = llm.call("safety-verdict", "haiku",
                                   llm_calls.safety_verdict_prompt(cls, inputs.pr_title, preview),
                                   schemas.validate_safety_verdict)
                inputs.llm_safety_holds = verdict["holds"]
            decision = evaluate(inputs)
            res.arm = decision
            for c in decision.conditions:
                if c.warning:
                    log(f"phase6.5 WARNING ({c.name}): {c.warning}")
            log("phase6.5: " + ("ARMED" if decision.armed else
                                "HELD — " + "; ".join(f"({c.number}) {c.reason or c.name}"
                                                      for c in decision.holds)) + log_suffix)
            return {"inputs": inputs, "decision": decision, "mc_flag": _mc_flag}

        _run_removed_guard_fix(gh, llm, git, worktree, plan, pr, body, log)
        _arm = _evaluate_arm()
        inputs, decision, _mc_flag = _arm["inputs"], _arm["decision"], _arm["mc_flag"]
        # ---- Phase 6.5-fix: one in-run fix round for holds on conditions {2, 3, 11, 12, 14, 16, 19} ----
        # Runs between the first arming evaluation and everything that records or posts it.
        # It edits code only; the unchanged _evaluate_arm judges the new head. A rejected
        # round resets the tree and the original decision stands.
        _fr_first_decision = decision
        if pr:
            _fr_sd = _state_dir(out_dir, live, state_dir)
            _fr_targets = fix_round.targets(decision)
            _fr_tried = bool((live or state_dir is not None)
                             and holdrepeat.fix_round_tried(_fr_sd, slug, _fr_targets))
            _fr_ctx: dict = {}
            _fr_posts = fix_round.DeferredPosts(gh)

            def _reviewer_bar_verdict():
                from harness import reviewer_bar
                v = reviewer_bar.check(reviewer_bar.harness_root(),
                                       reviewer_bar.default_record_path())
                log(f"fix-round: reviewer bar {'PASS' if v.passed else 'FAIL'} ({v.reason})")
                return v

            def _fr_recheck(head_before, security_seat=None):
                seat_out: dict = {}
                pre = {same_run_threads._key(f.path, f.body)
                       for f in _armable_mod.holding_findings(res.findings)}
                pre_conf = set(res.unresolved_conformance)
                degraded_before = len(res.degraded_agents)
                degraded = False
                delta = reviewcache.file_delta(
                    _fr_before, reviewcache.per_file_patch_ids(git.diff_vs_base()))
                if delta:
                    # The fix commit is still local: hold the review's comments and post
                    # them only after an accepted push (a rejected round posts nothing).
                    _orig_gh = review_phase.gh
                    review_phase.gh = _fr_posts
                    try:
                        n, c_, m_, ck_, cf_ = _same_run_delta_review(
                            review_phase, meta, cls, plan, git, gh, res, delta, worktree,
                            master_sha, log, security_model=security_seat,
                            seat_out=seat_out)
                        _fr_ctx.update(cls=c_, meta=m_, cache_key=ck_, cache_files=cf_)
                    except Exception as e:  # noqa: BLE001 - an unreviewed fix is never accepted
                        log(f"phase6.5-fix: delta re-review failed ({e.__class__.__name__})")
                        degraded = True
                    finally:
                        review_phase.gh = _orig_gh
                if len(res.degraded_agents) > degraded_before:
                    degraded = True
                post = {same_run_threads._key(f.path, f.body)
                        for f in _armable_mod.holding_findings(res.findings)}
                after = conformance.check(plan, git.conformance_files(), git.diff_vs_base(),
                                          phase5_status=phase5, resolutions={},
                                          pr_body=gh.pr_body() or body,
                                          read_file=git.read_worktree_file)
                res.unresolved_conformance = after
                rc = {"new_holding": sorted(post - pre),
                      "conformance_added": sorted(set(after) - pre_conf),
                      "degraded": degraded}
                if security_seat is not None:
                    # Report the seat only when the delta review actually ran on it.
                    rc["security_seat"] = seat_out.get("seat")
                return rc

            def _fr_commit(msg):
                return _commit_with_gate_fix(git, worktree, msg, log, phase="phase6.5-fix",
                                             llm=None, res=res, ledger=True)

            def _fr_fidelity_fix(_remaining):
                # `remediate` takes no timeout; the round's deadline check right after this
                # call rejects an overrun.
                selected, source = select_fidelity_verdict(
                    inputs.fidelity_verdict, inputs.fidelity_verdict_2,
                    inputs.fidelity_tree_2, inputs.current_tree)
                if selected != "NOT READY":
                    return {"ran": False, "reason": "not-not-ready"}
                fid = res.fidelity or {}
                path = ((fid.get("same_run_repin") or {}).get("verdict_path") or fid.get("verdict_path")
                        if source == "verdict-2" else fidelity.verdict_path(pr))
                texts = fidelity.blocking_finding_texts(path)
                pr_files = git.conformance_files()
                kept = [t for t in texts if not unplanned_scope.is_unplanned_scope(t)
                        and fidelity_filefix.named_paths(t, pr_files, line_suffix=True)]
                if not kept:
                    scoped = [t for t in texts if not unplanned_scope.is_unplanned_scope(t)]
                    why = "unplanned-scope-only" if texts and not scoped else "no-file-blocker"
                    return {"ran": False, "reason": why}
                try:
                    packet = fidelity.build_packet(
                        out_dir, master_sha, git.head_tree(), plan, git.diff_vs_base(review.ref), body, pr,
                        phase4b_ran=getattr(res, "phase4b_code_ran", False),
                        worktree=worktree or ".", packet_name="fidelity-packet-fix-round",
                        plan_text=_backed_amendments(gh, plan, pr, log, slug=getattr(res, "slug", ""))[1])
                except HarnessError as e:
                    log(f"phase6.5-fix: fidelity packet failed ({e.kind})")
                    return {"ran": False, "reason": "packet-failed"}
                outcome: dict = {}
                # pr_number=None leaves out the `gh pr edit` note. The agent can still run
                # `gh pr edit` itself, so a discarded round writes `_fr_body` back
                # (fix_round.restore_pr_body, backlog#2092).
                fidelity.remediate(llm, git, out_dir, worktree or ".", packet, path, master_sha,
                                   log=log, commit=_fr_commit, push=lambda: "", pr_number=None,
                                   work_list=[{"hold": "12", "text": t} for t in kept],
                                   outcome=outcome,
                                   withheld=tuple(t for t in texts if t not in kept))
                return {"ran": True, "blockers": len(kept), "outcome": outcome.get("reason")}

            def _fr_meta_fix(remaining):
                argv = [os.path.join(worktree or "", "bin", "run-meta-checks-local"),
                        "--stage", "pre-push", "--base", "origin/master"]
                return metafix.attempt_meta_fix(git=git, llm=llm, repo=worktree or "",
                                                argv=argv, commit=_fr_commit, log=log,
                                                timeout=remaining)

            def _fr_conflict_rereview():
                return _fix_round_conflict_rereview(llm, git)

            _fr_prior = None
            _fr_pre = decision
            _fr_deadline_at = fix_round.shared_deadline()
            for _fr_round in range(1, fix_round.MAX_FIX_ROUNDS + 1):
                _fr_snap = fix_round.snapshot(res)
                # Read lazily: run_fix_round calls it only once the round passes its skip
                # checks, so a skipped round leaves the body cache alone.
                _fr_body: list = []

                def _fr_take_body(_cache=_fr_body):
                    if not _cache:
                        _cache.append(fix_round.snapshot_pr_body(gh, pr, log))
                    return _cache[0]
                # Each round's delta review covers only that round's edits.
                _fr_before = reviewcache.per_file_patch_ids(git.diff_vs_base())
                fr = fix_round.run_fix_round(
                    decision=decision, res=res, gh=gh, llm=llm, git=git, worktree=worktree or ".",
                    plan=plan, pr=pr, out_dir=out_dir, log=log,
                    commit=_fr_commit,
                    recheck=_fr_recheck, already_tried=_fr_tried if _fr_prior is None else False,
                    inputs=inputs,
                    fidelity_fix=_fr_fidelity_fix if pr else None,
                    conflict_rereview=_fr_conflict_rereview if pr else None,
                    meta_fix=_fr_meta_fix if live else None,
                    security_bar=_reviewer_bar_verdict,
                    prior=_fr_prior, deadline_at=_fr_deadline_at, body_snapshot=_fr_take_body)
                if _fr_prior is None and (fr.get("status") != "skipped"
                                          or fr.get("reason") == "holdrepeat-same-holds"):
                    # Other skips leave result.json byte-identical; the already-tried skip
                    # is kept so the sticky can show its line.
                    res.fix_round = fr
                if fr.get("status") != "skipped":
                    if git.is_dirty():
                        fix_round.clean_tree(git)
                        if git.is_dirty():
                            raise HarnessError("fix-round-dirty-tree",
                                               "the fix round left uncommitted edits it could not clear")
                pushed = ""
                if fr.get("status") == "accepted":
                    try:
                        pushed = _push_with_gate_fix(
                            git, log, "phase6.5-fix", llm=None, worktree=worktree,
                            out_dir=out_dir, res=res, gh=gh,
                            pr=(pr if isinstance(git, LiveGit) else None)) or fr["sha"]
                    except HarnessError as e:
                        log(f"phase6.5-fix: push failed ({e.kind}); discarding the round")
                        fr["pr_body"] = fix_round.restore_pr_body(gh, pr, _fr_take_body(),
                                                                  out_dir=out_dir, log=log)
                        if git.drop_commit(fr["head_before"]) or git.head() != fr["head_before"]:
                            raise HarnessError("fix-round-undo-failed",
                                               "push failed and the undo did not land") from e
                        fix_round.restore(res, _fr_snap)
                        fr["status"], fr["reason"], fr["reevaluate"] = "rejected", "push-failed", False
                        fr["defer"] = []
                        fr["row_repairs"] = []
                        fix_round.write_record(out_dir, fr, _fr_prior)
                if fr.get("status") == "accepted" or (fr.get("status") == "no-change"
                                                      and fr.get("reevaluate")):
                    fix_round.flush(gh, pr, fr, pushed or git.head(), log)
                    if fr.get("status") == "accepted":
                        _fr_posts.replay(pushed or git.head(), log)
                    res.findings, res.scored_findings = same_run_threads.prune_findings(
                        res.findings, res.scored_findings, fix_round.prune_keys(fr))
                    if _fr_ctx:
                        cls, meta = _fr_ctx["cls"], _fr_ctx["meta"]
                        cache_key, cache_files = _fr_ctx["cache_key"], _fr_ctx["cache_files"]
                    unresolved = res.unresolved_conformance
                    _write_conformance_handoff(out_dir, unresolved)
                    if fr.get("status") == "accepted":
                        sha = git.head()
                        _prior_repin = dict((res.fidelity or {}).get("same_run_repin") or {})
                        _repin_fidelity_after_same_run(llm, git, gh, out_dir, worktree, plan,
                                                       master_sha, body, pr, pushed or sha, res, log)
                        _keep_fix_round_kind(res, _prior_repin)
                        _rejudge_fidelity_after_fix_round(llm, git, gh, out_dir, worktree, plan,
                                                          master_sha, body, pr, pushed or sha,
                                                          res, log)
                    fix_round.apply_plan_repair(plan, fr, out_dir, log)
                    _clear_meta_flag_after_fix_round(fr, git, res, log)
                    _arm = _evaluate_arm(log_suffix=" (post-fix-round)")
                    inputs, decision, _mc_flag = _arm["inputs"], _arm["decision"], _arm["mc_flag"]
                if _fr_prior is not None and fr.get("status") != "skipped":
                    res.fix_round = fix_round.with_rounds(_fr_prior, fr)
                    fix_round._write(out_dir, res.fix_round)
                if _fr_round >= fix_round.MAX_FIX_ROUNDS:
                    break
                _fr_stop = fix_round.second_round_stop(
                    fr, fix_round.targets(_fr_pre), fix_round.targets(decision), _fr_deadline_at)
                if _fr_stop:
                    if fr.get("status") != "skipped":
                        log(f"phase6.5-fix: no round 2 ({_fr_stop})")
                    break
                log("phase6.5-fix: blocked target set shrank; starting round 2")
                _fr_prior, _fr_pre = fr, decision
                _fr_posts = fix_round.DeferredPosts(gh)
            _fr_line = fix_round.summary_line(res.fix_round or fr)
            if _fr_line:
                log(f"phase6.5-fix: {_fr_line}")
        if pr:
            _nit_head = git.head()
            _nit_rec = nit_round.maybe_run(
                res=res, inputs=inputs, decision=decision, gh=gh, llm=llm, git=git, worktree=worktree,
                pr=pr, log=log,
                out_dir=out_dir,  # nit round saves replaced PR bodies here
                commit=lambda msg: _commit_with_gate_fix(git, worktree, msg, log, phase="phase6.5-fix",
                                                         llm=None, res=res, ledger=True),
                push=lambda: _push_with_gate_fix(git, log, "phase6.5-fix", llm=None, worktree=worktree,
                                                 out_dir=out_dir, res=res, gh=gh,
                                                 pr=(pr if isinstance(git, LiveGit) else None)))
            if git.head() != _nit_head:
                sha = git.head()  # nit round moved the head
        # Review cache write: normal-completion path only, so a raised HarnessError
        # never persists arms from a run that failed mid-way.
        if cache_key is not None and res.pr_number:
            _write_review_cache(res, cache_key, cache_files, cache_rec, cache_dir, slug,
                                out_dir, review_phase.gates(cls), log,
                                body_hash=reviewcache.body_hash_of(copy["summary_md"]))
        if (live or state_dir is not None) and res.hold_repeat is None:
            res.hold_repeat = _record_hold_repeat(res, decision, slug, worktree,
                                                  _state_dir(out_dir, live, state_dir), log)
        if ((live or state_dir is not None)
                and (res.fix_round or {}).get("status") in ("no-change", "accepted", "rejected")):
            holdrepeat.record_fix_round(
                _state_dir(out_dir, live, state_dir), slug,
                target_numbers=fix_round.targets(_fr_first_decision),
                status=res.fix_round["status"], sha=res.fix_round.get("sha", ""))
        fid = res.fidelity or {}
        fid["selected"], fid["selected_source"] = select_fidelity_verdict(
            inputs.fidelity_verdict, inputs.fidelity_verdict_2,
            inputs.fidelity_tree_2, inputs.current_tree)
        res.fidelity = fid
        state.checkpoint("fidelity", res)
        _post_sticky = None   # bound below when a PR exists; Phase 7's re-arm re-posts through it
        if pr:
            # Posted BEFORE arming on purpose: `--auto` merges immediately when the checks
            # are already green, and merge-digest-notify.yml reads the last marker comment
            # at merge time. A comment posted after the merge would arrive too late.
            vpath = fid.get("verdict_path") or fidelity.verdict_path(pr)
            digest = fidelity.digest_lines(worktree, master_sha, vpath, out_dir,
                                           fid.get("verdict_1") is not None)
            rsha = _last_remediation_commit(fid)
            ci_line = ("CI: local verification "
                       f"{getattr(res.phase5, 'value', res.phase5)}; "
                       "GitHub checks are watched after this comment")
            if rsha:
                ci_line += f"; remediation commit {rsha} is inside that watch"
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
                    digest + second_review.digest_clear_lines(decision_),
                    fidelity.findings_excerpt(vpath, fid.get("verdict_1") is not None),
                    fidelity.sticky_terminal(fid),
                    diff_id=fid.get("diff_id", ""), plan_hash=fid.get("plan_hash", ""),
                    own_id=fid.get("own_id", ""),
                    reused_from=res.reused_from,
                    fix_round_line=fix_round.summary_line(res.fix_round),
                    conflict_section=_conflict_report_section(
                        git, worktree, prior_body_),
                    posted_at=time.strftime("%Y-%m-%d %H:%M:%S %Z"))
                try:
                    cid_ = gh.pr_sticky_verdict(pr, sticky_)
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
            # Digest at the top of the PR body, from the same rows the sticky printed.
            # Still BEFORE arming, and never able to change it: log-and-continue.
            try:
                drows = fidelity.digest_rows_for_display(
                    digest, fid, kept_titles=fid.get("kept_unplanned") or ())
                if all(" unavailable — " in r for r in drows):
                    log("phase6.5: merge digest all degraded; PR body digest left as is")
                else:
                    cur = gh.pr_body_fresh() or ""
                    new = upsert_merge_digest(cur, render_merge_digest(drows + fix_round.digest_rows(res.fix_round or {})))
                    if new != cur:
                        gh.pr_edit_body(pr, new)
                    log("phase6.5: merge digest upserted into PR body")
            except (HarnessError, OSError, subprocess.SubprocessError) as e:
                log(f"phase6.5: merge digest body write failed ({e.__class__.__name__}: {e})")
            # Review-owed decision: AFTER the sticky post (the script reads the body this
            # run composed and the tree it ends on) and BEFORE arming (a launched
            # /pr-review races an `--auto` merge no worse than the skill path does).
            # Fire-and-log: arming never reads the result, the sticky-post-failed contract.
            canned_ro = (fixture or {}).get("review_owed") if not live else None
            if isinstance(canned_ro, dict) and canned_ro.get("verdict"):
                # replay-only seam, the checks_outcome pattern: live mode never reads it
                ro = dict(canned_ro)
            else:
                ro = fidelity.fire_review_owed(worktree, master_sha, pr, sticky,
                                               inputs.current_tree, out_dir,
                                               live=live, log=log)
            fid["review_owed"] = ro
            log(f"phase6.5 review-owed: {ro.get('verdict')} ({ro.get('reason')})"
                + (f"; {ro['command']}" if ro.get("command") else ""))
            # Owner-card evidence for a fidelity.py edit. Display only: nothing that
            # arms, holds or exits reads it, and post_for_pr never raises.
            if live and pr:
                try:
                    if fidelity_evidence.should_run(git.changed_files()):
                        log("phase6.5: " + fidelity_evidence.post_for_pr(
                            worktree, master_sha, pr,
                            Path(__file__).resolve().parent / "out"))
                except Exception as exc_:  # evidence must never touch the run
                    log(f"phase6.5: fidelity evidence skipped ({type(exc_).__name__})")
        if live and pr:
            # After the posted verdict (the carry reads it) and before arming.
            inputs, decision = _rearm_after_carry(
                gh, git, llm, log, res, inputs, decision, worktree=worktree, pr=pr, plan=plan,
                slug=slug, state_dir=_state_dir(out_dir, live, state_dir),
                post_sticky=_post_sticky, ci_line=ci_line)
        if decision.armed:
            gh.pr_merge_auto(pr)
        elif pr:
            # A held run is newer evidence than any arm, hand-set ones included, except an
            # owner approval that still covers the diff.
            _held_run_disarm(gh, git, log, live=live, worktree=worktree, pr=pr, res=res)  # arm-site held run
        state.checkpoint("arm", res)

        if res.degraded_agents:
            current = gh.pr_body() or body
            if "## Review Unavailable" not in current:
                note = ("\n\n## Review Unavailable\n\n"
                        "The compiled post-plan harness could not parse the reply from: "
                        + ", ".join(res.degraded_agents)
                        + ". Those checks did not run; auto-merge was not armed. "
                          "Re-run the review or review this PR by hand before merging.\n")
                gh.pr_edit_body(pr, current + note)

        # ---- Phase 7/8: CI watch + confirm -----------------------------
        res.ci_head = sha or None
        if mode == "replay":
            fx_ci = (fixture or {}).get("checks_outcome")
            outcome = (ciwatch.CiOutcome(fx_ci["exit"], fx_ci.get("failed", []))
                       if fx_ci else ciwatch.derive_from_trace((fixture or {}).get("ci")))
        elif live and pr:
            if bg_ci is not None and bg_ci.sha == sha:
                log(f"phase7: reusing background CI watch for {sha[:8]}")
            else:
                log("phase7: watching CI (gh pr checks --watch)…")
            outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg_ci,
                                             verify_head=True,
                                             allow_stacked_child=(stacked_restarts == 0))
            if outcome.stacked_child is not None:
                _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, bg_ci=bg_ci)
            if outcome.diverged:
                _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence,
                                           disarm=True)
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
        # reads or writes `decision`. Its `before_push` hook disarms an armed PR.
        # `_rearm_after_ci_fix` (held runs) and `_recheck_armed_after_fix` (armed runs)
        # are the only places Phase 7 may replace it. Replay enters only when the fixture scripts the
        # re-watches, so every legacy red-CI fixture keeps its pass-through.
        fix_loop_ran = False
        fix_enabled = ("ci_fix_rewatch" in (fixture or {}) if mode == "replay"
                       else bool(live and pr))
        fix_push_disarmed: list[bool] = []

        def _disarm_before_fix_push() -> None:
            if decision.armed and pr and not fix_push_disarmed:
                gh.pr_disable_auto_merge(pr)      # disarm BEFORE the fix push
                still_armed = getattr(gh, "pr_auto_merge_armed", None)
                if still_armed is not None and still_armed(pr):
                    gh.pr_disable_auto_merge(pr)  # the adapter swallows errors: retry once
                    if still_armed(pr):
                        # Unconfirmed: leave the flag unset so the post-push recheck disarms.
                        log("phase7 armed recheck: disarm before a fix push NOT confirmed")
                        return
                fix_push_disarmed.append(True)
                log("phase7 armed recheck: disarmed before a fix push")

        if fix_enabled and outcome.exit_code == 8:
            sha, outcome = _ci_fix_loop(git, gh, llm, log, res, worktree=worktree, pr=pr,
                                        sha=sha, outcome=outcome, out_dir=out_dir,
                                        mode=mode, fixture=fixture,
                                        run_started=run_started,
                                        md_state_dir=(_state_dir(out_dir, live, state_dir)
                                                      if (live or state_dir is not None) else None),
                                        slug=slug,
                                        diff_base=None if review.parent is None else review.ref,
                                        before_push=_disarm_before_fix_push,
                                        stacked_restarts=stacked_restarts)
            res.ci_head = sha or None
            res.ci_outcome = {0: "green", 8: "failed"}.get(outcome.exit_code,
                                                           "indeterminate")
            log(f"phase7 ci(after fix loop): exit={outcome.exit_code} "
                f"failed={outcome.failed}")
            fix_loop_ran = True

        if fix_loop_ran and outcome.exit_code == 0 and not decision.armed and pr:
            decision = _rearm_after_ci_fix(
                git, gh, llm, log, res, state, inputs, decision, outcome,
                worktree=worktree, pr=pr, sha=sha, live=live, fixture=fixture,
                out_dir=out_dir, state_dir=_state_dir(out_dir, live, state_dir), slug=slug,
                flag=_mc_flag, post_sticky=_post_sticky, plan=plan, master_sha=master_sha)
            if _rereview_fidelity_after_ci_fix(llm, git, gh, out_dir, worktree, plan, master_sha,
                                               body, pr, sha, res, log):
                _post_sticky(decision, f"CI: green after Phase 7 fix loop on {(sha or '')[:8]}; "
                             "plan fidelity re-reviewed on the head tree", "phase7 re-review")
        elif fix_loop_ran and decision.armed and pr:
            decision = _recheck_armed_after_fix(
                git, gh, log, res, state, inputs, decision, live=live, fixture=fixture,
                pr=pr, sha=sha, post_sticky=_post_sticky,
                disarmed=bool(fix_push_disarmed))

        if _should_resolve_behind(live, pr, decision, outcome):
            sha, outcome = _resolve_behind(git, gh, log, res, worktree, pr, sha,
                                           outcome, out_dir,
                                           run_started=run_started,
                                           stacked_restarts=stacked_restarts)
            res.ci_head = sha or None
            res.ci_outcome = {0: "green", 8: "failed"}.get(outcome.exit_code,
                                                           "indeterminate")

        armed_final = decision.armed
        if live and pr:
            armed_final = _settle_approved_diff(gh, git, log, res, worktree=worktree, pr=pr,
                                                armed=decision.armed)
        res.terminal = _compute_terminal(res, armed_final)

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
                f"suppressing {e.kind} ({(e.detail or '')[:120]})")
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
        # A Phase 5-5.5 failure can land while the background review is still running.
        # Wait for it so the review checkpoint lands as it did when Phase 4 ran first;
        # its own error must not replace the one that ended the run.
        if join_review is not None:
            try:
                join_review()
            except (Exception, usage_pause.UsagePause) as e:  # noqa: BLE001
                log(f"phase4: background review failed after the run failed ({e!r})")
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
KEPT_SCOPE_ONLY_OUTCOME = "kept-scope-owner-only"


def _kept_scope_only_round(prior_verdict_path, kept_all) -> bool:
    """True when every blocking finding of the prior verdict is a kept [unplanned-scope]
    item. A body edit cannot clear those, so the re-review is skipped. Fails open (False)."""
    try:
        blocking = fidelity.verdict_items(prior_verdict_path or "").get("blocking") or []
        kept = [unplanned_scope.title_of(i.get("text") or "")
                for i in kept_all or [] if isinstance(i, dict)]
        return holdrepeat.kept_scope_only(blocking, kept)
    except Exception:  # noqa: BLE001 - any doubt runs the review
        return False


def _last_remediation_commit(fid: dict) -> str | None:
    """The last commit a remediation round actually authored, or None.

    fid["remediation_sha"] is a round label: it reads BODY_ONLY_SHA after a body-only
    round. Anything that treats it as a git object -- the Phase 6.5 remote-head check,
    the Phase 7 CI watch -- must use this instead, or it compares the PR head against
    the literal string "body-only" and fails closed as remote-head-diverged.
    """
    sha = fid.get("remediation_sha")
    if sha != BODY_ONLY_SHA:
        return sha or None
    for r in reversed(fid.get("rounds") or []):
        s = r.get("remediation_sha")
        if s and s != BODY_ONLY_SHA:
            return s
    return None


def _prior_packet_body(out_dir: str, round_num: int) -> str | None:
    """The PR body the immediately-preceding review read: fidelity-packet/pr-body.md for
    round 1, fidelity-packet-{round_num}/pr-body.md after. None when unreadable."""
    name = "fidelity-packet" if round_num == 1 else f"fidelity-packet-{round_num}"
    try:
        with open(os.path.join(out_dir, name, "pr-body.md")) as fh:
            return fh.read()
    except OSError:
        return None


def _body_signature(body: str | None) -> str:
    """The comparable part of a PR body: everything outside the files-changed and merge-digest blocks.

    Older harness runs wrote <!-- files-changed:begin -->..<!-- files-changed:end --> on every
    round, so that block churns whenever the diff grows and says nothing about whether
    the fixer touched the body. Strip it, then strip surrounding whitespace; what is
    left is the prose a human or an agent wrote. An unbalanced marker pair is left
    intact rather than guessed at -- the same bounds check strip_change_blocks uses.
    """
    return strip_runner_blocks(body).strip()


def _round_model(round_num: int) -> str:
    """Sonnet fixes round 1; a round that did not clear the verdict escalates to Opus.

    Escalation is across rounds, never across retries: a flaky CLI call is not worth
    an Opus spawn.
    """
    return "sonnet" if round_num == 1 else "opus"


def _protected_lines_dropped(before: str, after: str) -> bool:
    """True when the fixer removed a heading or HTML comment line the body had."""
    keep = [ln for ln in (before or "").splitlines()
            if ln.lstrip().startswith(("#", "<!--"))]
    have = set((after or "").splitlines())
    return any(ln not in have for ln in keep)


def _mark_notes_round_remediation(fid: dict) -> None:
    """Record a READY notes round as a body-only remediation.

    A commit round that already wrote a real sha keeps it: that round cleared the
    blocking findings, and the terminal line names it. findings_round and
    rounds_completed stay as the round loop left them, because the notes round
    never appends to fid["rounds"] and both keys are read against that list.
    """
    if not fid.get("remediation_sha"):
        fid["remediation_sha"] = BODY_ONLY_SHA


def _notes_body_round(llm, git, gh, out_dir, worktree, plan, master_sha, pr, res,
                      prior_verdict_path, findings, round_num, log):
    """One PR-body-only pass for a READY WITH NOTES verdict whose notes are all pr-copy.

    ("READY", verdict_path) on a passed bounded recheck; (None, None) otherwise. On
    (None, None) the PR body reads what the READY WITH NOTES review read."""
    rec = {"findings": len(findings), "outcome": None}
    res.fidelity["notes_round"] = rec
    if not res.fidelity.get("plan_hash") or not _plan_hash(plan):
        # body_recheck declines a plan-blind run; skip the fix call it would waste.
        rec["outcome"] = "plan-hash-missing"
        return None, None
    raw_before = gh.pr_body_fresh()
    prior_body = _prior_packet_body(out_dir, round_num)
    if not raw_before or prior_body is None:
        rec["outcome"] = "body-unreadable"
        return None, None
    fixed = fidelity.fix_pr_copy_notes(llm, raw_before, findings, out_dir,
                                       round_num=round_num, log=log)
    if fixed is None:
        rec["outcome"] = "fix-unavailable"
        return None, None
    fixed, restored = restore_manual_testing_section(fixed, raw_before)
    if restored:
        log("phase5.5 notes round: reverted fixer edit to ## Manual Testing")
    if _protected_lines_dropped(raw_before, fixed):
        rec["outcome"] = "protected-line-dropped"
        log("phase5.5 notes round: fixer dropped a heading or marker line; body left as is")
        return None, None
    body = strip_change_blocks(fixed)
    body = _apply_backlog_closes(body, plan, log)
    body = _upsert_no_adr_markers(body, plan)
    name_status = name_status_text(git.diff_vs_base())
    gh.pr_edit_body(pr, body)
    # try/finally (no BaseException handler): any error, a UsagePause included,
    # restores the original body and still propagates unchanged.
    recheck_done = False
    try:
        v_n, _tree, path_n, reason = fidelity.body_recheck(
            llm, git, out_dir, worktree or ".", plan, master_sha, body, prior_body,
            pr, prior_verdict_path, name_status,
            res.fidelity.get("plan_hash"), _plan_hash(plan),
            round_num=round_num, log=log, notes=findings)
        recheck_done = True
    finally:
        if not recheck_done:
            rec["outcome"] = "recheck-raised"
            try:
                gh.pr_edit_body(pr, raw_before)
            except Exception as restore_err:  # keep the original error visible
                log(f"phase5.5 notes round: body restore failed after recheck error: {restore_err}")
    if v_n == "READY":
        rec["outcome"] = "ready"
        return v_n, path_n
    rec["outcome"] = reason or "recheck-declined"
    gh.pr_edit_body(pr, raw_before)
    log(f"phase5.5 notes round: recheck declined ({rec['outcome']}); body restored, notes file as before")
    return None, None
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
    why = gitutil.owned_remote_tip(lease, pre_head, tip, git.worktree, run_git=run_git)
    if not why:
        # the ownership helpers' `git fetch origin` may have moved the tracking ref to
        # the foreign tip; put it back before failing closed
        gitutil.restore_tracking_ref(remote, branch, lease, git.worktree, run_git=run_git)
        _fail_closed_on_divergence(
            None, log, None, phase,
            f"remote head {tip[:8]} diverged from lease {lease[:8] or 'none'} and "
            f"local {pre_head[:8]} with different content; refusing to push over it",
            disarm=False)
    # the ownership helpers' fetch may already have moved the tracking ref to tip
    cur = gitutil.tracking_sha(branch, git.worktree, run_git=run_git, remote=remote)
    if cur != tip and not gitutil.adopt_tracking_ref(remote, branch, tip, cur,
                                                     git.worktree, run_git=run_git):
        log(f"{phase}: refs/remotes/{remote}/{branch} moved during adopt; keeping lease")
        return
    log(f"{phase}: {remote}/{branch} moved {lease[:8] or 'none'} -> {tip[:8]} "
        f"({why}); lease refreshed")


def _run_thread_ingestion_phase(gh, llm, git, worktree, pr, pre_posting_ids, out_dir,
                                log, res, outcome_log_path=None) -> dict:
    """Phase 4.5 wrapper: same commit/push injection as the Phase 5.5 remediation.
    Swallows everything except gate-path-edit (a local commit touched a gate-owning
    path; shipping it later would bypass the gate), push-failed (the tree and origin
    disagree; nothing downstream can reason about the head) and remote-unreachable
    (GitHub is down; the run must reach exit 76)."""
    t0 = time.monotonic()
    try:
        out = run_thread_ingestion(
            gh, llm, git, worktree or ".", pr, pre_posting_ids, out_dir, log,
            outcome_log_path=outcome_log_path,
            include_outdated=True,   # Phase 4.5 re-runs drain outdated trusted threads left by earlier runs
            commit=lambda msg: _commit_with_gate_fix(
                git, worktree, msg, log, phase="phase4.5", llm=llm, res=res, ledger=True),
            push=lambda: _push_with_gate_fix(git, log, "phase4.5", llm=llm,
                                             worktree=worktree, out_dir=out_dir,
                                             res=res, gh=gh,
                                             pr=(pr if isinstance(git, LiveGit) else None)))
    except HarnessError as e:
        if e.kind in ("gate-path-edit", "push-failed", "remote-unreachable"):
            raise
        log(f"phase4.5: thread ingestion failed ({e.kind}: {e.detail}); continuing, "
            "condition (11) keeps the hold")
        out = {"found": 0, "fixed": 0, "declined": 0, "skipped": 0, "last_sha": None,
               "error": _redact(f"{e.kind}: {e.detail}")}
    except Exception as e:  # noqa: BLE001 - never block the run on this step
        log(f"phase4.5: thread ingestion failed ({e!r}); continuing")
        out = {"found": 0, "fixed": 0, "declined": 0, "skipped": 0, "last_sha": None,
               "error": _redact(repr(e))}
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
                raise HarnessError("remote-head-diverged", f"{phase}: {r.evidence}")
            if r.action == "synced":
                log(f"{phase}: {r.evidence}; nothing to push")
                return r.remote_sha
    for attempt in range(1, _MAX_PUSH_RETRIES + 1):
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
                    f"{(e.detail or '')[:300]}")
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
                          f"{phase}: pre-commit-adr-gate: {out.strip()[:300]}")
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
            log(f"{phase}: ADR draft step timed out: {(e2.detail or '')[:300]}")
            raise
        if e2.kind == "adr-draft-gate" and "|" in (e2.detail or ""):
            # staged, then adr-check still failed: record the path for the DM
            rel, _sha, _ = e2.detail.split("|", 2)
            res.adr_drafted, res.adr_path = True, rel
            res.adr_draft_model = adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]
        log(f"{phase}: ADR draft failed ({e2.kind}): {(e2.detail or '')[:300]} "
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
        try:
            drafted = adr_draft.draft(llm, git, worktree, out_dir, log,
                                      phase=phase, plan_path=plan_path)
        except HarnessError as e2:
            if e2.kind in (SUBPROCESS_TIMEOUT, PRECOMMIT_HANG):
                log(f"{phase}: ADR draft step timed out: {(e2.detail or '')[:300]}")
                raise
            if e2.kind == "adr-draft-gate" and "|" in (e2.detail or ""):
                # committed, then adr-check still failed: record the path for the DM
                rel, sha, _ = e2.detail.split("|", 2)
                res.adr_drafted, res.adr_path = True, rel
                res.adr_draft_model = adr_draft.MODEL_MAP[adr_draft.ADR_DRAFT_MODEL]
            log(f"{phase}: ADR draft failed ({e2.kind}): {(e2.detail or '')[:300]} "
                "- failing closed")
            raise e from e2
        res.adr_drafted, res.adr_path, res.adr_draft_model = (
            True, drafted.path, drafted.model)
        log(f"{phase}: ADR drafted at {drafted.path} model={drafted.model} "
            f"commit={drafted.sha[:12]} - re-pushing once")
        try:
            return _push_with_lease_retry(git, log, phase, pr=pr, worktree=worktree)
        except HarnessError as e3:
            if e3.kind == "local-gate":
                log(f"{phase}: hook still denied after the ADR draft "
                    f"(class={classify_local_gate_denial(e3.detail or '')}) - "
                    f"{drafted.path} stays committed locally; failing closed")
            raise


_GATE_FIX_PUSH_SUBJECT = "chore: auto-fix local pre-push gate denial"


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
            fix_commit = git.commit_all(f"{_GATE_FIX_PUSH_SUBJECT}\n\n{_GATE_FIX_NOTE}")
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
    """A merged stacked child PR moved the remote head after review. Deliberately
    outside the HarnessError tree, so no inner `except HarnessError` can swallow it;
    only run()'s outer handler catches it."""

    def __init__(self, phase, remote_sha, child_prs, evidence):
        super().__init__(evidence)
        self.phase, self.remote_sha, self.child_prs = phase, remote_sha, tuple(child_prs)


def _restart_for_stacked_child(gh, log, pr, phase, r, *, bg_ci=None):
    """Disarm, stop the old-tree CI watch, drop the old-tree verdict, then raise."""
    if pr:
        gh.pr_disable_auto_merge(pr)  # stacked child: disarm before restart
    if bg_ci is not None:
        ciwatch.reap_background_watch(bg_ci)  # stacked child: stop the old-tree CI watch
    if pr:
        try:
            os.remove(fidelity.verdict_path(pr))  # stale old-tree verdict must not arm
        except OSError:
            pass
    prs = ", ".join(f"#{n}" for n in r.child_prs)
    log(f"{phase}: stacked child PR(s) {prs} merged into this branch; auto-merge "
        f"disarmed; restarting review, CI and arming on {r.remote_sha[:8]}")
    raise StackedChildAdopted(phase, r.remote_sha, r.child_prs, r.evidence)


def _reconcile_or_restart(git, gh, log, pr, sha, worktree, phase, *, stacked_restarts,
                          bg_ci=None, gh_cmd=None, run_git=None):
    """reconcile_remote_head for a post-review site. The stacked-child case is
    allowed only on the first pass; on the restart pass it comes back diverged."""
    r = gitutil.reconcile_remote_head(pr, sha, git.head(), git.branch(), worktree,
                                      gh_cmd=gh_cmd, run_git=run_git,
                                      allow_stacked_child=(stacked_restarts == 0))
    if r.action == "stacked-child":
        _restart_for_stacked_child(gh, log, pr, phase, r, bg_ci=bg_ci)
    return r


def _record_stacked_child(res, sc) -> None:
    """Pass-1 result after a stacked child adoption. FAILED, so any caller that
    does not re-run fails closed."""
    res.terminal = TerminalState.FAILED
    res.error_kind = "stacked-child-restart"
    res.error = f"stacked-child-restart: {sc}"
    res.stacked_child_restart = (", ".join(f"#{n}" for n in sc.child_prs)
                                 + f" merged into this branch at {sc.remote_sha[:8]} ({sc.phase})")


def _review_reuse(restored, interdiff, stacked_restarts):
    """The restart pass reviews the whole adopted tree: no cached or interdiff review."""
    if stacked_restarts:  # restart pass reviews the whole tree
        return None, None
    return restored, interdiff


def _hunk_positions(diff: str) -> dict:
    """{path: [new-side hunk range]} per file section. The patch-id the carry keys on
    ignores these, so a rebase can move every line under an unchanged id."""
    return {path: re.findall(r"^@@ -\S+ \+(\S+) @@", section, re.M)
            for path, section in reviewcache.split_diff_by_file(diff).items()}


def _prefire_carry(cache_dir, slug, cache_key, review, review_phase, cls, meta, log, git):
    """(review 4-tuple, pre-fire run id) when the pre-fire record may stand in for this
    run's review, else (None, ""). Every decline logs its reason, drops the stale record
    and leaves today's full review to run. The carried findings were never posted, so
    the caller posts them through ReviewPhase.post_results."""
    def _decline(reason):
        log(f"prefire-carry: declined ({reason}); full review runs")
        prefire_review.consume(cache_dir, slug)
        return None, ""

    record, why = prefire_review.load(cache_dir, slug)
    if record is None:
        return _decline(why)
    current = prefire_review.CarryKey(
        slug, cache_key.get("diff_id", ""), cache_key.get("plan_hash", ""),
        cache_key.get("review_version", ""), review_phase.depth, review.parent is not None,
        _is_fix_title(meta or {}))
    arm, reason = prefire_review.carry_predicate(record, current)
    if arm is None:
        return _decline(reason)
    try:
        record_gates = review_gates_for(cls, record["depth"])  # carry-record-gates
    except (TypeError, ValueError, KeyError) as e:
        return _decline(f"record gates unavailable: {e}")
    restored = reviewcache.restore_review(arm, record_gates)
    if restored is None:
        return _decline("restore_review rejected the carried arm")
    # The carried findings carry pre-fire line numbers; shift them onto the current hunks.
    reviewed = record.get("hunks")
    if not isinstance(reviewed, dict):
        return _decline("record has no hunk positions")
    try:
        positions = _hunk_positions(git.diff_vs_base())
    except (HarnessError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        return _decline(f"hunk positions unreadable: {e}")
    findings = []
    for f in restored[0]:  # carry-hunk-remap
        new_line, why = _remap_line(f.path, f.line, reviewed, positions)
        if why:
            return _decline(why)
        if new_line != f.line:
            log(f"prefire-carry: remapped {f.path}:{f.line} -> {new_line}")
            f = dataclasses.replace(f, line=new_line)
        findings.append(f)
    scored = []
    for s in restored[2]:  # same shift; an unmappable scored entry keeps its line
        new_line, why = _remap_line(s.get("path"), s.get("line"), reviewed, positions)
        scored.append(dict(s, line=new_line) if not why and new_line != s.get("line") else s)
    for d in record.get("dispositions") or []:
        if isinstance(d, dict):
            log(f"prefire-carry: implementer marked {d.get('path')}:{d.get('line')} "
                f"{d.get('action')}: {d.get('reason', '')}")
    return (findings, review_phase.gates(cls), scored, []), record["run_id"]  # carry-current-gates


def _hunk_range(rng) -> tuple:
    """(start, count) from a new-side range "start" or "start,count"."""
    start, _, count = str(rng).partition(",")
    return int(start), int(count) if count else 1


def _remap_line(path, line, reviewed: dict, positions: dict) -> tuple:
    """(line, "") with `line` shifted from its pre-fire hunk to the same hunk's current
    start, or (line, reason) when no safe shift exists. The carry already matched the
    patch-id, so each file keeps its hunks in order and only their starts can move."""
    if not path or not isinstance(line, int) or isinstance(line, bool):
        return line, ""
    old, new = reviewed.get(path), positions.get(path)
    if old == new:
        return line, ""
    if not isinstance(old, list) or not isinstance(new, list) or len(old) != len(new):
        return line, f"hunk count changed since pre-fire review: {path}"
    try:
        pairs = [(_hunk_range(o), _hunk_range(n)) for o, n in zip(old, new)]
    except ValueError:
        return line, f"hunk ranges unparseable: {path}"
    for (o_start, o_count), (n_start, _) in pairs:
        # A count-0 hunk (pure deletion) anchors on its start line.
        if o_start <= line <= o_start + max(o_count, 1) - 1:
            return line + (n_start - o_start), ""
    return line, f"finding line outside every pre-fire hunk: {path}:{line}"


def _fail_closed_on_divergence(gh, log, pr, phase: str, evidence: str, *,
                               disarm: bool, deleted_lease: str = "") -> None:
    """Remote PR head was rewritten with different content. Never push over it.
    `deleted_lease`: the branch is gone from the remote; the full lease SHA rides on
    the error so `_already_shipped` can check whether GitHub merged exactly it."""
    if disarm and pr:
        gh.pr_disable_auto_merge(pr)
    log(f"{phase}: ERROR {evidence}; failing closed (remote-head-diverged)")
    err = HarnessError("remote-head-diverged", f"{phase}: {evidence}")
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
        _fail_closed_on_divergence(gh, log, pr, "phase6.5", r.evidence, disarm=False)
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
                _fail_closed_on_divergence(gh, log, pr, "phase7", r.evidence, disarm=True)
            if r.action == "synced":
                log(f"phase7: {r.evidence}")
                sha = r.remote_sha
        _refresh_and_reprove(git, log, "phase7", attempt)
        sha = _push_with_lease_retry(git, log, "phase7", pr=pr,
                                     worktree=worktree) or git.head()
        _live_wt = bool(worktree and os.path.isdir(worktree))
        bg = ciwatch.start_background_watch(worktree, pr, sha, out_dir,
                                            **({'verify_head': True} if _live_wt else {}))
        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                         **({'verify_head': True, 'allow_stacked_child': stacked_restarts == 0} if _live_wt else {}))
        if outcome.stacked_child is not None:
            _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child, bg_ci=bg)
        if outcome.diverged:
            ciwatch.reap_background_watch(bg)
            _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence, disarm=True)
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
    tail = " | ".join(_error_tail(e.output or e.detail))
    log(f"phase7 ci-fix attempt {attempt}: model={cifix.CI_FIX_MODEL_ID} "
        f"outcome={last} stage={stage} sha={str(sha)[:8]}")
    log(f"phase7 ci-fix {stage}-time denial: {tail or '(no output captured)'}")
    trail.append(f"attempt {attempt}: {last} ({stage}-time): {tail or 'no output captured'}")
    if stage in ("commit", "push"):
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


def _fetch_failed_log(gh, log, run_id, job_id, dest, *, wait_left, run_started):
    """Fetch one failed job's log into dest. gh refuses while the run ("run N") or
    the job ("job N") is still in progress. A run refusal reads the finished job
    through the jobs API at once; otherwise refetch every _LOG_POLL_SECS until
    wait_left runs out or the ci-fix budget could no longer fund an attempt.
    Returns (ok, wait_left). On a give-up dest is removed, so nothing downstream
    reads a refusal as a log."""
    while True:
        gh.run_log_failed(run_id, job_id, dest)
        kind = cifix.log_in_progress(_read_log(dest))
        if kind is None:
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
        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                         timeout=int(remaining - 120), verify_head=True,
                                         allow_stacked_child=(stacked_restarts == 0))
    finally:
        ciwatch.reap_background_watch(bg)
    if outcome.stacked_child is not None:
        _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child)
    if outcome.diverged:
        _fail_closed_on_divergence(gh, log, pr, "phase7", outcome.evidence, disarm=True)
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
            seen_run_ids = set()
            for run_id, _job_id in refs.values():
                if run_id not in seen_run_ids:
                    seen_run_ids.add(run_id)
                    gh.run_rerun_failed(run_id)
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
            # Probe still red — continue loop
            outcome = probe_outcome
            last = None
            continue

        # Ceiling and budget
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
                _fail_closed_on_divergence(gh, log, pr, "phase7", r.evidence, disarm=True)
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
                    if e.kind == "remote-head-diverged":
                        raise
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
        refs = cifix.failed_job_refs(checks, names)
        stuck: list[str] = []
        wait_left = _LOG_WAIT_SECS
        for name, (run_id, job_id) in refs.items():
            safe_name = re.sub(r"[^A-Za-z0-9]+", "-", name)
            log_dest = os.path.join(fix_dir, f"{safe_name}.log")
            ok, wait_left = _fetch_failed_log(gh, log, run_id, job_id, log_dest,
                                              wait_left=wait_left, run_started=run_started)
            if ok:
                log_paths[name] = log_dest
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
                                                                        if carveout.active else ())),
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
            if e.kind in ("remote-head-diverged", _PR_MERGED_MID_FIX):
                raise
            last = _phase7_stop(log, trail, attempt, sha, stage, e)
            break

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
            elif verdict.action == "apply":
                baseline = cifix_ship.meta_run_id(gh.pr_checks_json(pr))
                # The fixer's body may drop or lower the Merge danger line; re-apply the floor.
                gh.pr_edit_body(pr, _merge_danger_body(verdict.body, worktree,
                                                       git.diff_vs_base(), log, "phase7",
                                                       state_dir=md_state_dir, slug=slug,
                                                       round_start_body=_md_round_start))
                body_applied = True
                log("phase7 ci-fix: body proposal applied")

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
        elif new == "":
            last = "no-change"
            _keep_reply(replies, attempt, "no-change", reply)
        else:
            gate_hits = cifix.ci_fix_denied_edits(git.changed_files(f"{new}^"))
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
                pre_push_head, head_before = new, git.head()
                try:
                    if before_push:
                        before_push()      # armed PR: disarm before the ci-fix push
                    pushed = _push_with_gate_fix(
                        git, log, "phase7", llm=llm, worktree=worktree,
                        out_dir=out_dir, res=res, gh=gh,
                        pr=(pr if isinstance(git, LiveGit) else None))
                    # Only a head the push path moved (catch-up rebase, ADR draft)
                    # replaces the fix commit's own sha.
                    sha = pushed if pushed and pushed != head_before else new
                except HarnessError as push_err:
                    if push_err.kind == "remote-head-diverged":
                        raise
                    last = _phase7_stop(log, trail, attempt, sha, "push", push_err,
                                         local_sha=new)
                    break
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
                        outcome = ciwatch.watch_or_reuse(worktree, pr, sha, out_dir, bg,
                                                         timeout=int(remaining - 120),
                                                         verify_head=True,
                                                         allow_stacked_child=(stacked_restarts == 0))
                    finally:
                        ciwatch.reap_background_watch(bg)
                    if outcome.stacked_child is not None:
                        _restart_for_stacked_child(gh, log, pr, "phase7", outcome.stacked_child)
                    if outcome.diverged:
                        _fail_closed_on_divergence(gh, log, pr, "phase7",
                                                   outcome.evidence, disarm=True)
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
                if outcome.exit_code != 8:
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
    log(f"phase7 ci-fix: ceiling reached - {len(trail)} attempt(s), survivors={survivors}")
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
        parity_lane=parity_lane.arm_input_value(worktree or ".", git.branch(), git.conformance_files),
        fidelity_gate_edit_only=second_review.selected_gate_edit_only(res.fidelity or {}, pr,
                                                                      cur_tree),
        fidelity_blocking_findings=second_review.selected_blocking_findings(
            res.fidelity or {}, pr, cur_tree),
        llm_safety_holds=[])
    # Phase 6.5 may have posted a kept-scope word into one slot. Put the reviewer's raw
    # word back there, so the downgrade below decides afresh against the fresh state.
    _posted_src = (res.fidelity or {}).get("posted_source")
    if _posted_src == "verdict-2":
        new.fidelity_verdict_2 = res.fidelity.get("verdict_2")
    elif _posted_src is not None:
        new.fidelity_verdict = res.fidelity.get("verdict_1")
    # The downgrade runs first, as in Phase 6.5: the seat and the add-only safety verdict
    # must both see the posted word.
    _apply_kept_downgrade(new, res, git, gh, worktree, plan, master_sha, pr, log)
    nd = evaluate(new)
    preview = nd
    if preview.second_review_candidates:
        # Before the preview, so a cleared PR still reaches the add-only safety verdict.
        new = second_review.review_pass(new, pr, git.head_tree, git.diff_vs_base, plan, log,
                                        second_review.spawner(llm, worktree))
        preview = evaluate(new)
    if not preview.holds:
        verdict = llm.call("safety-verdict", "haiku",
                           llm_calls.safety_verdict_prompt(new.classification, new.pr_title,
                                                           preview),
                           schemas.validate_safety_verdict)
        new.llm_safety_holds = verdict["holds"]
    nd = evaluate(new)
    res.arm = nd
    log("phase7 re-arm: " + ("ARMED" if nd.armed else
                             "HELD — " + "; ".join(f"({c.number}) {c.reason or c.name}"
                                                   for c in nd.holds)))
    res.rearm = {"outcome": "armed" if nd.armed else "held", "post_fix_meta_rc": rc,
                 "holds": [c.number for c in nd.holds]}
    if ((live or state_dir is not None)
            and holdrepeat.structural_key(nd.conditions)
            != holdrepeat.structural_key(decision.conditions)):
        # armed -> observe() clears the record and the held marker; a different hold set ->
        # a fresh record (and marker clear). Same set -> leave Phase 6.5's record alone, so a
        # single run never sends a second repeat DM.
        res.hold_repeat = _record_hold_repeat(res, nd, slug, worktree, state_dir, log)
    if callable(post_sticky):
        post_sticky(nd, f"CI: green after Phase 7 fix loop on {(sha or '')[:8]}; "
                        "arming re-evaluated on the reviewed tree", "phase7 re-arm")
    if nd.armed:
        gh.pr_merge_auto(pr)          # AFTER the sticky re-post: merge-digest-notify reads the last marker
    state.checkpoint("arm", res)
    return nd


_FIX_PUSH_HOLD = "phase7 fix loop moved the branch past the reviewed tree"


def _recheck_armed_after_fix(git, gh, log, res, state, inputs, decision, *, live, fixture,
                             pr, sha, post_sticky, disarmed):
    """Phase 7: an armed PR whose fix loop pushed, or moved the reviewed tree, ends held.

    The rule `_rearm_after_ci_fix` applies to a held PR, applied to an armed one: review,
    conformance and fidelity evidence covers the Phase 6.5 tree only (backlog#2069).
    """
    cur_tree = git.head_tree()
    if not live and (fixture or {}).get("current_tree"):
        cur_tree = fixture["current_tree"]        # replay-only seam, parity with Phase 6.5
    if not disarmed:
        if cur_tree == inputs.current_tree:
            log("phase7 armed recheck: no fix push and the tree is unchanged, stays armed")
            return decision
        gh.pr_disable_auto_merge(pr)      # the tree moved without a fix-loop push
    held = evaluate(dataclasses.replace(
        inputs, current_tree=cur_tree,
        reviewer_arming_holds=[*inputs.reviewer_arming_holds, _FIX_PUSH_HOLD]))
    res.arm = held
    res.rearm = {"outcome": "disarmed-fix-push", "tree_65": inputs.current_tree,
                 "tree_now": cur_tree}
    log(f"phase7 armed recheck: HELD, HEAD tree {inputs.current_tree[:12]} -> "
        f"{cur_tree[:12]}; hold (21) stands")
    if callable(post_sticky):
        post_sticky(held, f"CI: fix loop moved {(sha or '')[:8]} past the reviewed tree; "
                          "auto-merge is off", "phase7 armed recheck")
    state.checkpoint("arm", res)
    return held


def _should_resolve_behind(live: bool, pr, decision, outcome) -> bool:
    """Call-site predicate for the Phase 7 BEHIND-resolution entry guard."""
    return bool(live and pr and decision.armed and outcome.exit_code == 0)


def _compute_terminal(res: RunResult, armed: bool) -> TerminalState:
    """Resolve terminal state after Phase 7; retry_cap beats armed."""
    if res.degraded_agents:
        return TerminalState.DEGRADED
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
        out = subprocess.run(["git", "-C", worktree, "diff", "--name-only", "--", "*.md"],
                             capture_output=True, text=True, errors="replace").stdout
    except OSError as exc:
        log(f"phase2: cannot remediate doc-staleness - git diff: {exc}")
        return -1
    n = len([p for p in out.splitlines() if p.strip()])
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
    the PR (pr_create is skipped when the PR exists). Condition (8) reads the title from
    gh.pr_meta(), never from this dict. The skip path still returns the live title so a
    later reader of copy["title"] cannot see a chore: title on a feat: PR. summary_md is
    "" there: the live body already carries the runner's Manual Testing section, and
    passing it back would log a false "stripped model-authored" line.

    Unparseable model output ("llm-invalid-output") falls back to the branch's own
    commit subject instead of failing the run, and returns degraded=True so the caller
    holds arming: an unreviewed title is exactly the feat-vs-chore judgment condition
    (8) depends on. Any other error kind still propagates.

    The model path returns schemas.coerce_pr_copy(copy, cls), so title, commit_subject and
    type agree and a diff with no GM-visible file (Classification.has_gm_visible False)
    can never open a feat: PR. The degraded path calls schemas.coerce_copy_type on the
    single subject string (the degraded dict has no type key). The skip path is
    deliberately left alone: its title is the live one, and retyping only the dict would
    let the pr_meta() fallback at the condition-(8) call site see chore: on a feat: PR.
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
        log(f"phase2: pr-copy DEGRADED ({(e.detail or '')[:200]}) — using commit subject")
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


def _apply_backlog_closes(body: str, plan, log) -> str:
    """Normalize closing keywords from the plan's `## Backlog issues` section.
    Plan-blind (plan.found False) or no section => both lists empty => passthrough."""
    issues = plan.backlog_issues if (plan and plan.found) else []
    closes = [n for k, n in issues if k == "closes"]
    refs = [n for k, n in issues if k == "refs"]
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
    WARN when the plan's closes disagree. Asks even when the plan lists none, so a
    plan-blind run still records the answer: on a master-based PR, sets
    res.backlog_closes ("backlog#N, ..." or "none") for the RESULT line and the
    finish DM. Never raises; never blocks arming."""
    closes = [n for k, n in (plan.backlog_issues if plan and plan.found else [])
              if k == "closes"]
    try:
        base, refs = gh.pr_closing_refs(pr)
        if closes:
            log(backlog_closes_mismatch(closes, base, refs))
        if base == "master" and res is not None:
            nums = sorted({n for repo, n in refs if repo.lower() == BACKLOG_REPO.lower()})
            res.backlog_closes = ", ".join(f"backlog#{n}" for n in nums) or "none"
            log(f"phase6: backlog closes on merge: {res.backlog_closes}")
    except Exception as e:
        log(f"phase2: backlog-closes self-check skipped ({str(e)[:120]})")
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
    line); a non-empty result marks the run degraded under `merge-danger`, which holds arming.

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


def _detector_root(worktree) -> str:
    """Repo root holding bin/lib/deleted-guards: always this harness's checkout, like plan-scope-conformance.

    Never the PR worktree: a PR that weakens the detector would judge its own condition (20).
    Tests stub the detector by monkeypatching this function.
    """
    return conformance._HARNESS_REPO_ROOT


def _run_removed_guard_fix(gh, llm, git, worktree, plan, pr, body, log) -> None:
    """Condition (20) pre-evaluate step: fill placeholder, filler or too-short Removed guards
    reasons that a Sonnet writer drafts and an Opus checker approves, then edit the PR body.

    Body only: it never commits. `_evaluate_arm` re-reads the live body, so the first evaluation
    sees the filled reasons, and the arm evaluate stays the only thing that clears (20). Any
    error leaves the body as it was, so the hold stays.
    """
    if not pr:
        return
    if not removed_guard_fix.enabled(os.environ):
        return
    def _fillable(text: str) -> bool:
        return any(h.startswith(removed_guard_fix.FILLABLE_PREFIXES)
                   for h in removed_guards.classify_body(text, []))
    try:
        # Cheap pre-check on the body `_evaluate_arm` will read; no fresh fetch, no LLM call.
        if not _fillable(gh.pr_body() or body):
            return
        # Write only on top of the body GitHub holds now, so a raw `gh pr edit` is not clobbered.
        live = gh.pr_body_fresh() or body
        if not _fillable(live):
            return
        diff = git.diff_vs_base()
        ok, rows = removed_guards.run_detector(
            _detector_root(worktree), diff,
            plan.path if (plan and getattr(plan, "found", False)) else None)
        if not ok:
            log("removed-guard-fix: detector not ok; skipped (condition 20 holds on DETECTOR-ERROR)")
            return
        res = removed_guard_fix.run(body=live, rows=rows, diff=diff, llm=llm, log=log)
        if res["status"] == "changed":
            gh.pr_edit_body(pr, res["body"])
            log(f"removed-guard-fix: filled {len(res['filled'])} reason(s), kept {len(res['kept'])}")
    except Exception as exc:  # removed-guard-fix fails closed
        log(f"removed-guard-fix: error, body left as it was: {exc}")


def _removed_guards_holds(worktree, diff_body: str, plan, arm_body: str) -> list[str]:
    """Condition (20) arm input: hold lines from the realized-diff rerun. Fails closed."""
    ok, rows = removed_guards.run_detector(
        _detector_root(worktree), diff_body,
        plan.path if (plan and getattr(plan, "found", False)) else None)
    if not ok:
        return ["removed-guards:DETECTOR-ERROR"]
    return removed_guards.classify_body(arm_body, [r[0] for r in rows])


def _review_base(git, log=None, label="phase5.5"):
    """The review base for reviewer-facing diffs (LiveGit.review_base). A git double that
    lacks the method reviews the master diff, as every run did before stacked review."""
    fn = getattr(git, "review_base", None)
    rb = fn() if callable(fn) else MASTER_REVIEW_BASE
    if log is not None:
        log(f"{label}: review base: {rb.describe()}")
    return rb


def _landed_later_review_inputs(git, review, log):
    """Review-base inputs for the planned-landed arming filter, or None on the master base.

    The Phase 5.5 reviewer judged the diff against ``review``. A file only the parent
    changed must not clear the reviewer's MISSING item. A git failure returns empty
    inputs, which keeps every planned-landed hold."""
    if review is None or review.parent is None:
        return None
    try:
        return git.conformance_files(review.ref), git.diff_vs_base(review.ref)
    except Exception as exc:  # noqa: BLE001
        log(f"arming: review-base landed-later inputs unreadable ({exc}); keeping planned-landed holds")
        return (), ""  # fail closed: empty review-base inputs keep every hold


def _unplanned_ctx(worktree, git, plan, master_sha, diff_body, log):
    """Classifier inputs for `unplanned_scope`, or None when any of them cannot be read.

    None holds every tagged hold-12 finding: `partition` keeps it off the fixer's list, no
    kept block is declared, and no verdict is downgraded. A detector failure counts, because
    a guard conflict could not be seen.
    """
    plan_path = plan.path if (plan and getattr(plan, "found", False)) else None
    try:
        if diff_body is None:
            diff_body = git.diff_vs_base()   # read here so a git failure stays inside the guard
        ok, rows = removed_guards.run_detector(_detector_root(worktree), diff_body, plan_path)
        if ok:
            plan_text = ""
            if plan_path:
                with open(plan_path, encoding="utf-8") as fh:
                    plan_text = fh.read()
            review = _review_base(git)
            changed = git.changed_files() if review.parent is None else git.changed_files(review.ref)
            base_sha = master_sha if review.parent is None else review.ref
            return unplanned_scope.context_for(worktree or ".", base_sha, plan_text,
                                               changed, rows)
    except (HarnessError, OSError, ValueError, subprocess.SubprocessError) as e:
        log(f"phase5.5: unplanned-scope context error ({e.__class__.__name__}: {e})")
    log("phase5.5: unplanned-scope context unavailable")
    return None


def _partition_unplanned(work, kept_all, worktree, git, gh, plan, master_sha, body, pr, res, log):
    """Split tagged hold-12 items off `work`, and declare every kept item in the PR body.

    Returns (work for the fixer, finding texts cut from the fixer's verdict). With nothing
    tagged and nothing kept so far, `work` comes back as is and nothing is read. `kept_all`
    carries kept items across rounds, so a later round cannot drop an earlier declaration.
    """
    if not kept_all and not any(item["hold"] == "12"
                                and unplanned_scope.is_unplanned_scope(item["text"])
                                for item in work):
        if unplanned_scope.KEPT_BEGIN in (body or ""):
            _declare_kept([], None, gh, body, pr, log)   # drop a stale block
        return work, []
    ctx = _unplanned_ctx(worktree, git, plan, master_sha, None, log)
    if ctx is not None:
        ctx["amendments"] = _backed_amendments(gh, plan, pr, log, slug=getattr(res, "slug", ""))[0]
    work, kept, held = unplanned_scope.partition(work, ctx)
    unplanned_scope.merge_kept(kept_all, kept, (ctx or {}).get("changed_paths", ()))
    res.fidelity["held_unplanned"] = [unplanned_scope.title_of(i["text"]) for i in held]
    log(f"phase5.5: unplanned-scope kept={len(kept)} held={len(held)}")
    if kept_all and ctx is not None:
        res.fidelity["kept_unplanned"] = [unplanned_scope.title_of(i["text"]) for i in kept_all]
        _declare_kept(kept_all, ctx, gh, body, pr, log)
    elif not kept_all and unplanned_scope.KEPT_BEGIN in (body or ""):
        _declare_kept([], ctx, gh, body, pr, log)   # nothing kept now: drop the stale block
    return work, [item["text"] for item in kept + held]


def _declare_kept(kept_all, ctx, gh, body, pr, log) -> None:
    """Upsert the kept block. A failed write leaves no marker, so the arming downgrade refuses."""
    try:
        cur = gh.pr_body_fresh() or body or ""
        new = unplanned_scope.upsert_kept_block(
            cur, unplanned_scope.render_kept_block(kept_all, ctx))
        if new != cur:
            gh.pr_edit_body(pr, new)
    except (HarnessError, OSError, subprocess.SubprocessError) as e:
        log(f"phase5.5: kept-unplanned body write failed ({e.__class__.__name__}: {e})")


def _backed_amendments(gh, plan, pr, log, slug: str = "") -> tuple[list, str | None]:
    """(backed owner amendments, packet plan text).

    Planned: the plan's `## Owner amendments` entries backed by their comments, and the plan
    with unbacked entries stripped. Plan-blind: the authentic fix-first approval comments,
    and the plan-blind marker followed by those amendments. ([], None) when there is none,
    when the plan is unreadable, when a plan may exist for `slug` (fail closed), or when the
    comments are unreadable, so the packet reads what it read before.
    """
    if not (plan and getattr(plan, "found", False) and getattr(plan, "path", "")):
        return _blind_amendments(gh, plan, pr, log, slug)
    try:
        with open(plan.path, encoding="utf-8") as fh:
            text = fh.read()
    except (OSError, ValueError) as e:
        log(f"owner-amendments: plan unreadable ({e}); packet reads the plan file")
        return [], None
    if not any(unplanned_scope._AMENDMENTS_HEADING_RE.match(ln) for ln in text.splitlines()):
        return [], text
    entries = unplanned_scope.parse_amendments(text)
    try:
        comments = gh.pr_comments_json(pr)
    except Exception as exc:  # fail closed: no entry is backed
        log(f"owner-amendments: comments unreadable; {len(entries)} entries withheld "
            f"from the reviewer: {exc}")
        return [], unplanned_scope.strip_unbacked(text, [])
    backed, unbacked = unplanned_scope.backed_amendments(entries, comments)
    for entry, reason in unbacked:
        log(f"owner-amendments: withheld entry {entry.comment_id} ({reason})")
    return backed, unplanned_scope.strip_unbacked(text, backed)


def _blind_amendments(gh, plan, pr, log, slug: str) -> tuple[list, str | None]:
    """The plan-blind channel: the PR's own fix-first approval comments are the record."""
    if plan is None or getattr(plan, "found", None) is not False:
        return [], None
    if not planfile.blind_is_clean(slug, explicit_path=os.environ.get("PLAN_FILE") or None):
        log("owner-amendments: plan not found but one may exist; comment amendments not used")
        return [], None
    try:
        comments = gh.pr_comments_json(pr)
    except Exception as exc:  # fail closed: no amendment
        log(f"owner-amendments: plan-blind comments unreadable; none used: {exc}")
        return [], None
    backed = unplanned_scope.comment_amendments(comments)
    if not backed:
        return [], None
    log(f"owner-amendments: plan-blind; {len(backed)} fix-first comment(s) used as amendments")
    return backed, unplanned_scope.blind_plan_text(fidelity.PLAN_BLIND_MARKER, backed)


_CARRY_STATES = ("no-label", "mismatch", "no-record")
_CARRY_POLL_S = 15
_CARRY_TIMEOUT_S = 900


def _try_owner_approval_carry(pr, worktree, log) -> str:
    """Run bin/owner-approve --carry and return its last RESULT word. Never raises."""
    tool = Path(_armable_mod.HS_CLASSIFIER).parents[1] / "owner-approve"
    try:
        proc = subprocess.run([str(tool), str(pr), "--carry", f"--poll={_CARRY_POLL_S}"], cwd=str(worktree),
                              capture_output=True, text=True, timeout=_CARRY_TIMEOUT_S)
    except Exception as exc:
        log(f"approval carry: {type(exc).__name__}")
        return "error"  # carry crashed: keep the dropped state
    lines = proc.stdout.splitlines()
    for ln in lines:
        if ln.startswith("owner-approve: not carried:"):
            log(ln)
    words = [ln[len("RESULT: "):].strip() for ln in lines if ln.startswith("RESULT: ")]
    return words[-1] if words else "error"


def _rearm_after_carry(gh, git, llm, log, res, inputs, decision, *, worktree, pr, plan, slug,
                       state_dir, post_sticky, ci_line):
    """Phase 6.5: carry the owner approval onto this head once this run's verdict is posted.

    `bin/owner-approve --carry` reads the posted verdict, so this runs after the first
    post_sticky call. Returns (inputs, decision), both unchanged unless the carry succeeded.
    """
    if not callable(post_sticky) or inputs.owner_approval not in _CARRY_STATES:
        return inputs, decision
    if not any(c.number == 7 for c in decision.holds):
        return inputs, decision  # (7) is not what holds this PR; skip the CI-record wait
    if _try_owner_approval_carry(pr, worktree, log) != "carried":
        return inputs, decision  # carry refused: the hold stands
    labels = gh.pr_labels()  # the carry just added human-approved
    plan_false = bool(plan.auto_merge_false or getattr(plan, "auto_merge_value", None) == "false")
    new = dataclasses.replace(
        inputs, pr_labels=labels, llm_safety_holds=[],
        owner_approval=resolve_owner_approval(gh, git, pr, labels, worktree, plan_false,
                                              branch=git.branch()))
    preview = evaluate(new)
    if preview.second_review_candidates:
        new = second_review.review_pass(new, pr, git.head_tree, git.diff_vs_base, plan, log,
                                        second_review.spawner(llm, worktree))
        preview = evaluate(new)
    if not preview.holds:
        verdict = llm.call("safety-verdict", "haiku",
                           llm_calls.safety_verdict_prompt(new.classification, new.pr_title, preview),
                           schemas.validate_safety_verdict)
        new.llm_safety_holds = verdict["holds"]
    nd = evaluate(new)
    res.arm = nd
    log("phase6.5 carry re-arm: " + ("ARMED" if nd.armed else
                                     "HELD — " + "; ".join(f"({c.number}) {c.reason or c.name}"
                                                           for c in nd.holds)))
    if holdrepeat.structural_key(nd.conditions) != holdrepeat.structural_key(decision.conditions):
        res.hold_repeat = _record_hold_repeat(res, nd, slug, worktree, state_dir, log)
    post_sticky(nd, ci_line, "phase6.5 carry")
    return new, nd


def _disarm_confirmed(gh, pr, log) -> None:
    for _ in range(2):
        gh.pr_disable_auto_merge(pr)
        if not gh.pr_auto_merge_armed(pr):
            return
    raise HarnessError("approved-diff-disarm", f"PR #{pr}: auto-merge still on after two disarm calls")


def _approved_diff_state(gh, git, worktree, pr, log, head_ref="HEAD") -> "approved_diff.State":
    """Does the owner's approval cover the own diff at head_ref? Any read error is unreadable."""
    try:
        comments = gh.pr_comments_json(pr)
        if approval_carry.genuine_approval(comments) is None:
            return approved_diff.State("not-approved")
        base_ref = f"origin/{gh.pr_base_ref()}"
        git.fetch_base(base_ref)
        if head_ref.startswith("origin/"):
            git.fetch_base(head_ref)
        fp = _armable_mod.current_diff_fingerprint(base_ref, head_ref, str(worktree))
        links = approval_ledger.read_links(str(worktree), git.branch())
        return approved_diff.classify(comments, links, fp)
    except Exception as exc:  # noqa: BLE001 - unreadable counts as changed
        log(f"approved-diff: could not read the approval state at {head_ref}: {exc}")
        return approved_diff.State("unreadable")


def _git_common_dir(worktree) -> str:
    out = subprocess.run(["git", "-C", str(worktree), "rev-parse", "--path-format=absolute",
                          "--git-common-dir"], capture_output=True, text=True, timeout=30, check=True)
    return out.stdout.strip()


def _approved_diff_notify(gh, git, log, *, worktree, pr, state, context) -> None:
    """DM the owner once per fingerprint with the changed lines. Never raises."""
    try:
        delta = None
        if state.approved_head:
            try:
                base_ref = f"origin/{gh.pr_base_ref()}"
                delta = approved_diff.own_diff_delta(str(worktree), base_ref, state.approved_head)
            except Exception as exc:  # noqa: BLE001 - the DM goes out without a delta
                log(f"approved-diff: delta unavailable: {exc}")
        message = approved_diff.reok_message(pr, state, delta, context)
        sent = approved_diff.notify_once(_git_common_dir(worktree), pr, state.fp or "unread",
                                         message, _dm)
        log(f"approved-diff: PR #{pr} {state.word} ({context}); re-approve DM sent={sent}")
    except Exception as exc:  # noqa: BLE001 - the disarm already happened
        log(f"approved-diff: DM failed: {exc}")


def _approved_diff_check(gh, git, log, res, *, worktree, pr, context, may_carry) -> None:
    """Turn auto-merge off when the owner's approval no longer covers the own diff."""
    state = _approved_diff_state(gh, git, worktree, pr, log)
    if state.word in ("not-approved", "covered"):  # approved-diff covered
        return
    log(f"approved-diff: PR #{pr} {state.word} ({context}); turning auto-merge off")
    _disarm_confirmed(gh, pr, log)  # approved-diff disarm
    if may_carry and state.word == "carry-eligible":
        return  # bin/owner-approve --carry decides after the verdict
    res.approved_diff_changed = True
    _approved_diff_notify(gh, git, log, worktree=worktree, pr=pr, state=state, context=context)


def _before_push_guard(gh, git, log, res, *, worktree):
    def _before_push() -> None:
        try:
            open_pr = gh.pr_open_number()
        except Exception as exc:  # an unread PR may hold an approval: block the push
            raise HarnessError("approved-diff-read", f"could not read the open PR before a push: {exc}")
        if open_pr:
            _approved_diff_check(gh, git, log, res, worktree=worktree, pr=open_pr,
                                 context="before a push", may_carry=True)
    return _before_push


def _owner_arm_stays(gh, git, log, *, worktree, pr, res) -> bool:
    """True only when the approval covers both this checkout's head and the PR's remote branch."""
    if res.approved_diff_changed:
        return False
    for head_ref in ("HEAD", f"origin/{git.branch()}"):
        if _approved_diff_state(gh, git, worktree, pr, log, head_ref=head_ref).word != "covered":
            return False
    return True


def _held_run_disarm(gh, git, log, *, live, worktree, pr, res) -> None:
    if not (live and _owner_arm_stays(gh, git, log, worktree=worktree, pr=pr, res=res)):
        gh.pr_disable_auto_merge(pr)  # held-run disarm
    else:
        log(f"arm: PR #{pr} held, but the owner approval covers the diff; auto-merge left as it is")


_REOK_HOLD = "the PR's own diff changed after the owner approved it; the owner must approve it again"


def _reok_holds(res) -> list:
    return [_REOK_HOLD] if res.approved_diff_changed else []


def _settle_approved_diff(gh, git, log, res, *, worktree, pr, armed) -> bool:
    """Last word on the approval before the terminal state. Never reports armed on a changed diff."""
    state = _approved_diff_state(gh, git, worktree, pr, log)
    if state.word in ("uncovered", "carry-eligible", "unreadable"):
        if not armed or res.approved_diff_changed:
            _approved_diff_check(gh, git, log, res, worktree=worktree, pr=pr,
                                 context="at the end of the run", may_carry=False)
            return False
    elif state.word == "covered" and not armed:
        try:
            if not gh.pr_auto_merge_armed(pr):
                msg = (f"PR #{pr}: your approval covers the diff but auto-merge is off. "
                       f"To turn it on: bin/owner-approve {pr} --finish --detach")
                sent = approved_diff.notify_once(_git_common_dir(worktree), pr,
                                                 f"{state.fp}-off", msg, _dm)
                log(f"approved-diff: PR #{pr} covered but auto-merge off; DM sent={sent}")
        except Exception as exc:  # noqa: BLE001 - a DM must never touch the run
            log(f"approved-diff: auto-merge-off DM skipped: {exc}")
    return armed and not res.approved_diff_changed


def _owner_approval_evidence(gh, git, worktree, pr, log, pr_body=None):
    """The owner-approve approval bound to the current diff, or None (fail closed)."""
    armable = _armable_mod
    try:
        base_ref = f"origin/{gh.pr_base_ref()}"
        git.fetch_base(base_ref)
        fp = armable.current_diff_fingerprint(base_ref, "HEAD", str(worktree))
        if fp is None:
            log("kept-downgrade: no diff fingerprint; owner approval not consulted")
            return None
        comments = gh.pr_comments_json(pr)
        approval = unplanned_scope.approval_from_comments(comments, fp)
        if approval is None:  # carry / fix-first scope fallback
            approval = approval_carry.harness_evidence(comments, str(worktree), git.branch(), base_ref, fp, pr_body)
        return approval
    except Exception as exc:  # fail closed: no approval
        log(f"kept-downgrade: owner approval unreadable: {exc}")
        return None


def _apply_kept_downgrade(inputs, res, git, gh, worktree, plan, master_sha, pr, log) -> None:
    """The one posted verdict: a NOT READY whose blockers are all owner-approved kept scope posts READY (or READY WITH NOTES). Owner evidence is a captured quote, or else a bin/owner-approve comment on the current diff that lists the item. Only the selected slot of inputs and fid["posted_verdict"] move. The verdict file, verdict_1/verdict_2 and rounds keep the reviewer's word."""
    fid = res.fidelity if res.fidelity is not None else {}
    res.fidelity = fid
    for key in ("posted_verdict", "posted_source", "kept_owner_scope"):
        fid.pop(key, None)   # every call decides afresh; a stale READY never survives
    selected, source = select_fidelity_verdict(
        inputs.fidelity_verdict, inputs.fidelity_verdict_2,
        inputs.fidelity_tree_2, inputs.current_tree)
    if selected != "NOT READY":
        return
    path = second_review.selected_fidelity_path(source, fid, pr)
    if not path or not any(unplanned_scope.is_unplanned_scope(t)
                           for t in fidelity.blocking_finding_texts(path)):
        return
    ctx = _unplanned_ctx(worktree, git, plan, master_sha, None, log)
    if ctx is not None:
        ctx["amendments"] = _backed_amendments(gh, plan, pr, log, slug=res.slug)[0]
    payload = owner_intent.load(res.slug)
    approval = None
    if not unplanned_scope.downgrade_applies(path, ctx, inputs.pr_body, payload):
        # Second evidence source: the owner's bin/owner-approve comment. Read only when
        # the body declares a kept block, so other PRs make no extra gh calls.
        declares_kept = unplanned_scope.KEPT_BEGIN in (inputs.pr_body or "")
        if not declares_kept:
            return
        approval = _owner_approval_evidence(gh, git, worktree, pr, log, pr_body=inputs.pr_body)
        if approval is None or not unplanned_scope.downgrade_applies(
                path, ctx, inputs.pr_body, payload, approval=approval):
            return
    word = unplanned_scope.owner_scope_word(path)
    if source == "verdict-2":
        inputs.fidelity_verdict_2 = word
    else:
        inputs.fidelity_verdict = word
    fid["posted_verdict"], fid["posted_source"] = word, source
    texts = fidelity.blocking_finding_texts(path)
    if approval is None:
        amendments = (ctx or {}).get("amendments", ())
        fid["kept_owner_scope"] = [
            {"title": unplanned_scope.title_of(t), "quote": unplanned_scope.owner_quote(t),
             "source": "amendment" if unplanned_scope.amendment_covers(t, amendments) else "capture"}
            for t in texts]
        covering = next((a for t in texts for a in amendments
                         if unplanned_scope.amendment_covers(t, [a])), None)
        if covering is not None:
            log(f"phase5.5: kept scope accepted by owner amendment {covering.comment_id}")
    else:
        captured = [unplanned_scope.owner_evidence_ok(t, payload) for t in texts]
        fid["kept_owner_scope"] = [
            {"title": unplanned_scope.title_of(t),
             "quote": unplanned_scope.owner_quote(t) if cap else approval.words,
             "source": "capture" if cap else "owner-approval"}
            for t, cap in zip(texts, captured)]
    fid["downgraded_unplanned"] = True
    log("phase5.5: blocking findings are all kept unplanned scope; declared in PR body")
    if approval is not None:
        log(f"phase5.5: kept scope accepted by the owner-approve comment of {approval.created_at}")


def _inject_removed_guards(copy: dict, plan, diff_body: str, worktree, log) -> bool:
    """Phase 2: upsert the `## Removed guards` block into copy["summary_md"].

    Runs right after _inject_scope_notes and touches only its own marker span. Each
    flagged key gets the impl session's reason from the reasons file under the git dir,
    or the placeholder, which holds condition (20). A detector error upserts nothing;
    the arm-time rerun then holds with DETECTOR-ERROR. Returns False on a detector error.
    """
    ok, rows = removed_guards.run_detector(
        _detector_root(worktree), diff_body,
        plan.path if (plan and getattr(plan, "found", False)) else None)
    if not ok:
        log("phase2 removed-guards: detector error")
        return False
    reasons = removed_guards.read_reasons(worktree) if worktree else {}
    copy["summary_md"] = removed_guards.upsert_block(
        copy["summary_md"], removed_guards.render_block(rows, reasons))
    for r in rows:
        log(f"phase2 removed-guard: {r[0]}")
    return True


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


def _mechanical_body_pass(git, gh, copy, copy_degraded, log, worktree=None) -> dict:
    """Phase 2 mechanical body pass: {corrected_body, findings}, or {} when skipped.

    No model call. Skips when pr-copy was degraded (the fallback body is a one-line
    stub with nothing to reconcile) or when the subject text resolves to empty. On the
    clean-tree rerun summary_md is '' and the subject is the live PR body, read through
    gh.pr_body_fresh() so a body edited on GitHub is what gets checked. Order is fixed:
    body_numbers.correct_body_numbers first, body_numbers.annotate_test_count_mismatches
    second, so the test-count note sits on the corrected text.
    """
    if copy_degraded:
        log("phase2: body pass skipped (pr-copy degraded)")
        return {}

    diff = git.diff_vs_base()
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
                           f"meta-checks filter-parse failure: {(result.stderr or '').strip()[:200]}",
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
        git.commit_all(f"chore: auto-remediate doc staleness\n\n{_REMEDIATION_NOTE}")
        result2 = subprocess.run(argv, cwd=repo_root, capture_output=True, text=True)
        last_result = result2
        rc2 = result2.returncode
        if rc2 == 3:
            raise HarnessError("local-gate",
                               f"meta-checks filter-parse failure: {(result2.stderr or '').strip()[:200]}",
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
        excerpt = output[-META_CHECK_OUTPUT_CAP:]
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
    return gatefix.attempt_gate_fix(llm, worktree, gate_text=e.detail or "",
                                    failed_cmd=e.cmd or "git", log=log, redact=_redact)


def _ledger_fp(git, worktree):
    """Diff fingerprint of HEAD for the approval ledger, or None. Never raises."""
    try:
        base = _merge_target(git)
        git.fetch_base(base)
        return _armable_mod.current_diff_fingerprint(base, "HEAD", str(worktree))
    except Exception:  # fail closed: no fingerprint, no link
        return None


def _head_sha(worktree) -> str:
    try:
        return subprocess.run(["git", "-C", str(worktree), "rev-parse", "HEAD"], capture_output=True,
                              text=True, timeout=30, check=True).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return ""


def _record_ledger_link(git, worktree, before, head_before, sha, log):
    after = _ledger_fp(git, worktree)
    if before is None or after is None:
        log("approval ledger: fingerprint unavailable; no link recorded")
        return
    if before == after or not head_before:
        return
    try:
        files = subprocess.run(["git", "-C", str(worktree), "diff", "--name-only", "--no-renames",
                                head_before, sha], capture_output=True, text=True, timeout=60,
                               check=True).stdout.splitlines()
        branch = git.branch()
    except (OSError, subprocess.SubprocessError):
        log("approval ledger: changed files unreadable; no link recorded")
        return
    if not approval_ledger.append_link(str(worktree), branch, "fix", before, after, sha, files):
        log("approval ledger: append failed; no link recorded")


def _commit_with_gate_fix(git, worktree, message, log, *args, ledger: bool = False, **kwargs):
    """Commit through the gate-fix path. ledger=True records the commit as post-plan's own."""
    before = _ledger_fp(git, worktree) if ledger else None
    head_before = _head_sha(worktree) if ledger else ""
    sha = _commit_with_gate_fix_unrecorded(git, worktree, message, log, *args, **kwargs)
    if ledger and sha:
        _record_ledger_link(git, worktree, before, head_before, sha, log)
    return sha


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
                f"(retry denial: {(e2.detail or '')[:200]}) - failing closed")
            raise e from None


def _master_sha(worktree: str | None) -> str:
    if not worktree:
        return "origin/master"
    proc = subprocess.run(["git", "-C", worktree, "rev-parse", "origin/master"],
                          capture_output=True, text=True)
    return proc.stdout.strip() or "origin/master"


def _harness_versions(worktree, master_sha, harness_root, log=None) -> tuple[str, str]:
    """(review_version, fidelity_version). Each arm hashes only its reviewer's inputs.
    Docs are read at master_sha; a doc absent there hashes as reviewcache.ABSENT.
    The SHA itself never enters either hash. "" fails that arm closed."""
    def _docs(paths):
        if not master_sha:
            return {}
        return {rel: fidelity._git_show(worktree, f"{master_sha}:{rel}") for rel in paths}

    review_v = reviewcache.review_version_hash(harness_root, _docs(reviewcache.REVIEW_DOC_PATHS))
    try:
        procedure = fidelity._find_procedure(worktree, master_sha, fidelity.PROCEDURE_PATHS,
                                             "fidelity-procedure")
    except HarnessError:
        if log:
            log("reviewcache: fidelity procedure unreadable, fidelity version empty (full fidelity)")
        return review_v, ""
    docs = _docs(reviewcache.FIDELITY_DOC_PATHS)
    return review_v, reviewcache.fidelity_version_hash(harness_root, procedure, docs)


def _conflict_key(branch: str) -> str:
    return (branch or "").translate(str.maketrans("/:", "--"))


def _conflict_report_section(git, repo: str, prior_body: str | None) -> str:
    try:
        return conflict_report.section_for(
            git.branch(), repo, prior_body=prior_body,
            flag_state=getattr(git, "last_conflict_flag_state", "") or "")
    except Exception:  # conflict report never changes verdict or exit code
        return f"{conflict_report.SECTION_BEGIN}\n{conflict_report.FAILURE_LINE}\n{conflict_report.SECTION_END}"


def _conflict_only_proof(git, cache_rec, cache_key, cache_files, log) -> bool:
    """Gather the three on-disk facts and run reviewcache.conflict_only_delta.
    Every read failure is a False proof (the ordinary key path then decides)."""
    from harness.adapters.gitad import lostwork_pre_path
    from harness.conflict import verdict_ok_path
    try:
        key = _conflict_key(git.branch())
        head = git.head()
    except Exception:
        return False
    if not key:
        return False
    try:
        with open(lostwork_pre_path(key)) as fh:
            pre_patch_id = fidelity.diff_patch_id(fh.read())
    except (OSError, ValueError):
        pre_patch_id = ""
    try:
        with open(f"/tmp/postplan-conflict-files-{key}.txt") as fh:
            manifest = [ln.strip() for ln in fh if ln.strip()]
    except (OSError, ValueError):
        manifest = []
    try:
        with open(verdict_ok_path(key, head)) as fh:
            verdict_ok = fh.readline().rstrip() == "CONFLICT-REVIEW=CLEAN"
    except (OSError, ValueError):
        verdict_ok = False
    why = reviewcache.conflict_only_failure(cache_rec, cache_key, cache_files, pre_patch_id,
                                            manifest, verdict_ok)
    if why:
        log(f"reviewcache: conflict-only delta not proven ({why})")
        return False
    delta = sorted(reviewcache.file_delta(cache_rec.get("per_file_ids"), cache_files))
    log(f"reviewcache: conflict-only delta proven ({len(delta)} file(s): {', '.join(delta)})")
    return True


def _interdiff_eligibility(cache_rec, cache_key, cache_files, gates, cls):
    """(delta, restored_tuple) when the review may run on the per-file delta only, else None."""
    if cache_rec is None:
        return None
    stored = cache_rec.get("key") or {}
    for f in ("plan_hash", "review_version"):
        if not cache_key.get(f) or stored.get(f) != cache_key.get(f):
            return None
    if not cache_key.get("diff_id") or stored.get("diff_id") == cache_key["diff_id"]:
        return None
    prior = reviewcache.restore_review(cache_rec.get("review"), gates)
    if prior is None:
        return None
    delta = reviewcache.file_delta(cache_rec.get("per_file_ids"), cache_files)
    if not delta or delta >= set(cache_files):
        return None
    if not reviewcache.subset_diff(cls.filtered_diff, delta):
        return None   # delta lives only in filtered-out files: never send agents an empty diff
    return delta, prior


def _review_phase_for(llm, gh, copy: dict, meta: dict | None, log, worktree: str | None = None) -> ReviewPhase:
    """Phase 4 review depth: the deeper of the Phase-2 body and the live PR body.

    An empty copy["summary_md"] is the clean-tree rerun (Phase 2 wrote nothing), so only the
    live body counts then. A live body that is absent or not a string reads as UNREADABLE,
    which is deep. Deepen only: no source can lower the depth another source chose.
    """
    sources: list[tuple[str, str | None]] = []
    if copy.get("summary_md"):
        sources.append(("phase2", copy["summary_md"]))
    live = (meta or {}).get("body")
    sources.append(("live", live if isinstance(live, str) else None))
    verdicts = [(name, *review_depth.classify_depth(body)) for name, body in sources]
    depth = review_depth.max_depth(*(d for _, d, _ in verdicts))
    log(f"review-depth: {depth} (" + ", ".join(f"{n}={r}" for n, _, r in verdicts) + ")")
    return ReviewPhase(llm, gh, depth=depth, log=log, worktree=worktree)


def _run_prefire_review(args, *, llm=None, state_dir: str | None = None,
                        out_dir: str | None = None) -> int:
    """Run the pre-fire review. A crash exits 3, since Python's default 1 means findings."""
    try:
        return _prefire_review_body(args, llm=llm, state_dir=state_dir, out_dir=out_dir)
    except Exception as e:  # prefire-crash-no-record
        traceback.print_exc()
        print(f"prefire-review: crashed ({type(e).__name__}: {e}); no record", file=sys.stderr)
        return 3


def _capped_prefire_exit(prior: dict, diff_id: str) -> int:
    """Exit code for a refused run: 0 only when the kept record reviewed this diff clean."""
    if prior.get("diff_id") != diff_id:
        print("prefire-review: the kept record reviewed a different diff; no new review")
        return 3
    arm = prior.get("review")
    restored = reviewcache.restore_review(arm, arm.get("gates")) if isinstance(arm, dict) else None
    if restored is None:
        print("prefire-review: the kept record's review arm does not restore; no new review")
        return 3
    findings = restored[0]
    _print_prefire_findings(findings)
    return 1 if findings else 0


def _print_prefire_findings(findings) -> None:
    for f in findings:
        print(f"{f.path}:{f.line} score={f.score} label={f.label} {(f.body or '')[:160]}")


def _prefire_review_body(args, *, llm, state_dir: str | None, out_dir: str | None) -> int:
    """--mode prefire-review: post-plan's Phase 4 review of the dirty tree, before the fire.

    Writes `<state_dir>/<slug>.prefire-review.json` for post-plan's carry. Posts nothing:
    the only gh adapter is RecordingGh. Exit 0 clean, 1 findings printed, 2 usage,
    3 no record (degraded agent, git or LLM failure). `llm`, `state_dir` and `out_dir`
    are test seams; live runs write under this harness copy's out/state.
    """
    def _err(msg):
        print(msg, file=sys.stderr)

    if not args.worktree:  # prefire-needs-worktree
        _err("usage: runner.py --mode prefire-review --worktree <path> [--plan <path>] "
             "[--dispositions <path>]")
        return 2
    worktree = os.path.abspath(args.worktree)
    gd = subprocess.run(["git", "-C", worktree, "rev-parse", "--path-format=absolute",
                         "--git-dir", "--git-common-dir"], capture_output=True, text=True)
    dirs = gd.stdout.split()
    if gd.returncode != 0 or len(dirs) != 2:
        _err(f"prefire-review: {worktree} is not a git work tree")
        return 2
    if os.path.realpath(dirs[0]) == os.path.realpath(dirs[1]):
        _err("prefire-review: refusing the main checkout; run it from a worktree")
        return 2
    try:
        dispositions = prefire_review.parse_dispositions(args.dispositions) if args.dispositions else []
    except (OSError, ValueError) as e:
        _err(f"prefire-review: bad --dispositions: {e}")
        return 2

    git = LiveGit(worktree, state_dir=_state_dir(out_dir or "", True, state_dir or None))
    state_dir = git.state_dir  # a live run's out/state unless a test passes its own
    slug = git.branch()
    branch = slug
    review_ref = git.review_base()
    if review_ref.parent:  # prefire-stacked-skip
        print("stacked branch: pre-fire review skipped, no record; post-plan reviews in full")
        prefire_review.consume(state_dir, slug)
        return 0
    stamp = time.strftime("%Y%m%dT%H%M%SZ", time.gmtime())
    out_dir = out_dir or os.path.join(HARNESS_ROOT, "out",
                                      f"prefire-{statefile.safe_slug(slug)}-{stamp}")

    def log(msg):
        print(msg, file=sys.stderr)

    try:
        synth = prefire_review.synth_commit(worktree)
        diff = git.diff_vs_base(target=synth)
        diff_id = fidelity.diff_patch_id(diff)
        per_file = reviewcache.per_file_patch_ids(diff)
        if not diff.strip() or not diff_id:
            _err("prefire-review: empty diff or no patch-id; no record")
            return 3
        cls = classify(git.changed_files(target=synth), diff, git.modified_files(target=synth))
    except (HarnessError, RuntimeError, OSError, subprocess.SubprocessError) as e:
        _err(f"prefire-review: git failed ({e}); no record")
        return 3
    plan = locate_plan(slug, explicit_path=args.plan) if args.plan else PlanInfo()
    plan_hash = _plan_hash(plan)
    review_version = _harness_versions(worktree, _master_sha(worktree), HARNESS_ROOT, log)[0]

    prior, _ = prefire_review.load(state_dir, slug)
    prior_runs = prior.get("run_count", 0) if prior else 0
    if prior and not prefire_review.same_cycle(prior, plan_hash):  # prefire-new-cycle
        prior_runs = 0  # a new plan resets the cap only; retain_prior still sees the findings
    if prior_runs >= MAX_PREFIRE_RUNS:  # prefire-run-cap
        print(f"pre-fire review cap reached ({prefire_review.MAX_PREFIRE_RUNS} runs); "
              "keeping the existing record")
        return _capped_prefire_exit(prior, diff_id)

    if llm is None:
        llm = ClaudeCli(UsageLedger(), out_dir=out_dir)
    title = "fix: " + branch if prefire_review.FIX_BRANCH_RE.search(branch) else branch  # prefire-fix-title
    meta = {"number": 0, "headRefOid": synth, "title": title, "body": ""}
    phase = _review_phase_for(llm, RecordingGh(out_dir), {"summary_md": ""}, meta, log, worktree)
    try:
        findings, gates, scored, degraded = phase.run(meta, cls, plan)
    except HarnessError as e:
        _err(f"prefire-review: review failed ({e.kind}); no record")
        return 3
    if degraded:  # prefire-degraded-no-record
        _err("prefire-review: degraded agents " + ", ".join(degraded) + "; no record")
        return 3
    if prior:
        try:
            findings, scored = prefire_review.retain_prior(prior, per_file, findings, scored,
                                                           dispositions)
        except ValueError as e:
            prefire_review.consume(state_dir, slug)
            _err(f"prefire-review: prior record unusable ({e}); no record")
            return 3
    run_id = f"prefire-{stamp}"
    arm = reviewcache.vet_review(findings, scored, degraded, gates, run_id)
    if arm is None:
        _err("prefire-review: review result failed vetting; no record")
        return 3
    doc = {"schema": prefire_review.SCHEMA_VERSION, "slug": slug, "branch": branch,
           "diff_id": diff_id, "per_file": per_file, "plan_hash": plan_hash,
           "hunks": _hunk_positions(diff),
           "review_version": review_version, "depth": phase.depth,
           "root_cause_checked": _is_fix_title(meta), "run_id": run_id,
           "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
           "run_count": prior_runs + 1, "review": arm, "dispositions": dispositions}
    try:
        prefire_review.save(state_dir, slug, doc)
    except OSError as e:
        _err(f"prefire-review: record write failed ({e}); no record")
        return 3
    _print_prefire_findings(findings)
    print(f"prefire-review: {len(findings)} finding(s); record "
          f"{prefire_review.record_path(state_dir, slug)}")
    return 1 if findings else 0  # prefire-exit

def _interdiff_review(review_phase, meta, cls, plan, delta, keep_findings, keep_scored, log,
                      security_model=None):
    sub = dataclasses.replace(cls, filtered_diff=reviewcache.subset_diff(cls.filtered_diff, delta))
    if security_model is None:
        findings, gates, scored, degraded = review_phase.run(meta, sub, plan, reused=keep_findings)
    else:
        findings, gates, scored, degraded = review_phase.run(
            meta, sub, plan, reused=keep_findings, security_model=security_model)
    log(f"reviewcache: interdiff reviewed {len(delta)} file(s), merged {len(keep_findings)} reused finding(s)")
    return (keep_findings + findings, gates, keep_scored + scored, degraded)


def _same_run_delta_review(review_phase, meta, cls, plan, git, gh, res, delta, worktree,
                           master_sha, log, security_model=None, seat_out=None):
    """Phase 4.5b delta re-review: review only the files the same-run fix changed.

    Returns ``(new_finding_count, cls, meta, cache_key, cache_files)``, all re-derived
    from the post-fix tree, so the review-cache record the run writes later is keyed to
    the diff its merged findings describe. Findings on unchanged files come from memory.
    """
    review = _review_base(git, log, "delta-review")
    files = git.changed_files() if review.parent is None else git.changed_files(review.ref)
    diff = git.diff_vs_base() if review.parent is None else git.diff_vs_base(review.ref)
    meta = gh.pr_meta() or meta
    review_cls = classify(files, diff, git.modified_files())
    cache_key, cache_files = _review_cache_context(git, worktree, master_sha, meta, plan,
                                                   HARNESS_ROOT, log,
                                                   diff=None if review.parent is None else diff)
    # The returned cls feeds arming (holds, safety verdict), so it always covers the master diff.
    cls = review_cls if review.parent is None else classify(
        git.changed_files(), git.diff_vs_base(), git.modified_files())
    if not reviewcache.subset_diff(review_cls.filtered_diff, delta):
        log("phase4.5b: delta lives only in filtered-out files; no delta review")
        return 0, cls, meta, cache_key, cache_files
    if seat_out is not None:
        seat_out["seat"] = security_model   # the seat really re-reviewed the delta
    keep_f, keep_s = reviewcache.reusable_by_path(res.findings, res.scored_findings, delta,
                                                  set(cache_files))
    findings, _gates, scored, degraded = _interdiff_review(review_phase, meta, review_cls, plan, delta,
                                                           keep_f, keep_s, log,
                                                           security_model=security_model)
    res.findings, res.scored_findings = findings, scored
    res.degraded_agents = list(res.degraded_agents) + list(degraded)
    res.review_delta = sorted(set(res.review_delta or ()) | set(delta))
    return len(findings) - len(keep_f), cls, meta, cache_key, cache_files


def _repin_fidelity_after_same_run(llm, git, gh, out_dir, worktree, plan, master_sha, body, pr,
                                   fix_sha, res, log) -> None:
    """Re-pin a tree-gated fidelity verdict 2 after a same-run fix commit moved the tree.

    Verdict 1 is not tree-gated, so with no verdict 2 there is nothing to re-pin. An
    indeterminate re-review leaves verdict 2 stale on purpose: condition (12) then
    ignores it and falls back to verdict 1.
    """
    if not (res.fidelity or {}).get("verdict_2"):
        return
    v, tree, path = fidelity.re_review(
        llm, git, out_dir, worktree or ".", plan, master_sha, gh.pr_body_fresh() or body, pr,
        fix_sha, res.fidelity.get("verdict_path") or fidelity.verdict_path(pr),
        round_num=fidelity.MAX_FIDELITY_ROUNDS + 1, log=log,
        owner_section=owner_intent.seat_section(getattr(res, "slug", "") or ""))
    if v is None:
        log("phase4.5b: fidelity re-pin indeterminate; condition (12) falls back to verdict 1")
        return
    res.fidelity["verdict_2"] = v
    res.fidelity["reviewed_tree_2"] = tree
    res.fidelity["same_run_repin"] = {"sha": fix_sha, "verdict": v, "verdict_path": path}


FIX_ROUND_REJUDGE_VERDICTS = ("READY", "READY WITH NOTES")


def _keep_fix_round_kind(res, prior_repin) -> None:
    """Keep `kind: "fix-round"` when a later round's repin rewrote the record without it.

    Round 2 re-pins a verdict 2 that round 1's re-judge set. The repin helper writes a
    new `same_run_repin` with no `kind`, so the sticky would lose the fix-round wording.
    """
    fid = res.fidelity or {}
    repin = fid.get("same_run_repin")
    if prior_repin.get("kind") == "fix-round" and repin and "kind" not in repin:
        repin["kind"] = "fix-round"


def _rejudge_fidelity_after_fix_round(llm, git, gh, out_dir, worktree, plan, master_sha, body, pr,
                                      fix_sha, res, log) -> None:
    """Re-judge fidelity on the post-fix head when verdict 1 passed and no verdict 2 exists.

    Only the fix round's accepted branch calls this. It writes verdict_2 / reviewed_tree_2
    from a real re-review and never sets remediation_sha. Any failure writes nothing, so
    the sticky keeps no Re-reviewed tree line and REVIEW-OWED still fires.
    """
    fid = res.fidelity
    if not fid or fid.get("verdict_2") is not None:
        return
    if fid.get("verdict_1") not in FIX_ROUND_REJUDGE_VERDICTS:
        return
    if not fix_sha:  # fix-round re-judge: no pushed commit
        log("fix-round: fidelity re-judge skipped - the round pushed no commit")
        return
    rejudge_tree_now = git.head_tree()
    if rejudge_tree_now == fid.get("reviewed_tree"):  # fix-round re-judge: head unchanged
        log("fix-round: fidelity re-judge skipped - head tree unchanged")
        return
    rj_verdict, rj_tree, rj_path = fidelity.re_review(
        llm, git, out_dir, worktree or ".", plan, master_sha, gh.pr_body_fresh() or body, pr,
        fix_sha, fid.get("verdict_path") or fidelity.verdict_path(pr),
        round_num=1, log=log,
        owner_section=owner_intent.seat_section(getattr(res, "slug", "") or ""))
    if rj_verdict is None or rj_tree is None:
        log("fix-round: fidelity re-judge produced no verdict - no Re-reviewed tree line")
        return
    fid["verdict_2"] = rj_verdict
    fid["reviewed_tree_2"] = rj_tree
    fid["same_run_repin"] = {"sha": fix_sha, "verdict": rj_verdict,
                             "verdict_path": rj_path, "kind": "fix-round"}
    log(f"fix-round: fidelity re-judged {rj_verdict} on tree {rj_tree}")


def _rereview_fidelity_after_ci_fix(llm, git, gh, out_dir, worktree, plan, master_sha, body, pr,
                                    fix_sha, res, log) -> bool:
    """Phase 7: re-review plan fidelity on the head after the ci-fix loop moved the tree.

    Runs only after `_rearm_after_ci_fix` refused with `refused-tree-moved`, and only when
    the passing verdict covered the Phase 6.5 tree, so the delta is the fix loop's own
    ledger commits. Writes verdict_2 / reviewed_tree_2 from a real re-review and returns
    True so the caller re-posts the sticky. Arming is untouched. An indeterminate result
    writes nothing: the sticky keeps the old tree and owner-approve re-fires post-plan.
    """
    rearm = res.rearm or {}
    if rearm.get("outcome") != "refused-tree-moved":
        return False
    fid = res.fidelity
    if not fid or not fix_sha:
        return False
    has_v2 = fid.get("verdict_2") is not None
    verdict = fid.get("verdict_2") if has_v2 else fid.get("verdict_1")
    covered = fid.get("reviewed_tree_2") if has_v2 else fid.get("reviewed_tree")
    if verdict not in FIX_ROUND_REJUDGE_VERDICTS:
        rearm["fidelity_rereview"] = {"outcome": "skipped-verdict-not-passing",
                                      "verdict": verdict}
        log(f"phase7 re-review: skipped - current verdict {verdict} does not pass")
        return False
    if covered != rearm.get("tree_65"):
        rearm["fidelity_rereview"] = {"outcome": "skipped-tree-mismatch", "covered": covered}
        log("phase7 re-review: skipped - verdict tree is not the Phase 6.5 tree; "
            "head moved by more than the ci-fix ledger commits")
        return False
    v, tree, path = fidelity.re_review(
        llm, git, out_dir, worktree or ".", plan, master_sha, gh.pr_body_fresh() or body, pr,
        fix_sha, fid.get("verdict_path") or fidelity.verdict_path(pr),
        round_num=fidelity.MAX_FIDELITY_ROUNDS + 1, log=log,
        owner_section=owner_intent.seat_section(getattr(res, "slug", "") or ""))
    if v is None or tree is None:
        rearm["fidelity_rereview"] = {"outcome": "indeterminate", "sha": fix_sha}
        log("phase7 re-review: indeterminate - sticky keeps the old tree; "
            "the next run reviews the head")
        return False
    fid["verdict_2"] = v
    fid["reviewed_tree_2"] = tree
    fid["same_run_repin"] = {"sha": fix_sha, "verdict": v, "verdict_path": path}
    rearm["fidelity_rereview"] = {"outcome": "re-reviewed", "sha": fix_sha, "verdict": v,
                                  "tree": tree}
    log(f"phase7 re-review: fidelity {v} on head tree {tree}")
    return True


def _write_review_cache(res, cache_key, cache_files, cache_rec, cache_dir, slug, out_dir,
                        gates, log, body_hash="") -> None:
    """Vet each arm and save the record. A reused arm is re-written verbatim so its
    run_id keeps naming the run that paid for the LLM call; an interdiff review is a
    fresh producer. Never raises: a cache write must not fail a run."""
    try:
        this_run = os.path.basename(os.path.normpath(out_dir))
        prior = cache_rec or {}
        rev_arm = (prior.get("review") if "review" in res.reused_from and not res.review_delta
                   else reviewcache.vet_review(res.findings, res.scored_findings,
                                               res.degraded_agents, gates, this_run))
        fid_arm = (prior.get("fidelity") if "fidelity" in res.reused_from
                   else reviewcache.vet_fidelity(res.fidelity, this_run))
        if fid_arm and "fidelity" not in res.reused_from and body_hash:
            fid_arm = dict(fid_arm, body_hash=body_hash)   # the prose check 4 graded
        if fid_arm and "fidelity" not in res.reused_from:
            fid_arm = dict(fid_arm, own_id=((getattr(res, "fidelity", None) or {})
                                            .get("own_id", "") or ""))
        if ("fidelity" in res.reused_from and fid_arm
                and (getattr(res, "fidelity", None) or {}).get("carry_reason") != "own-change"):
            fid_arm = dict(fid_arm, diff_id=cache_key["diff_id"])   # conflict-only: valid for the current diff
        doc = reviewcache.build_record(slug=slug, pr_number=int(res.pr_number), run_id=this_run,
                                       key=cache_key, per_file_ids=cache_files, review=rev_arm,
                                       fidelity=fid_arm)
        reviewcache.save_record(cache_dir, slug, doc)
        log("reviewcache: wrote record (review=%s fidelity=%s)" % tuple(
            "ok" if a else "skipped" for a in (rev_arm, fid_arm)))
    except Exception as exc:  # fail-open on the write: the next run simply misses
        log(f"reviewcache: record write skipped ({exc})")


def _review_cache_context(gitad, worktree, master_sha, meta, plan, harness_root, log, diff=None):
    """Key inputs for the review cache, taken AFTER Phase 4.5 (thread ingestion can move HEAD).
    Returns (key, per_file_ids). Any failure yields a key whose diff_id or arm version is ""
    so reviewcache.key_matches is False and every arm runs in full.
    diff, when given, is the review diff the reviewer will see; the key must hash that same text."""
    if diff is None:  # caller passed no review diff
        diff = gitad.diff_vs_base()
    per_file = reviewcache.per_file_patch_ids(diff)
    diff_id = fidelity.diff_patch_id(diff)
    review_version, fidelity_version = _harness_versions(worktree, master_sha, harness_root, log)
    key = reviewcache.make_key(diff_id=diff_id, plan_hash=_plan_hash(plan),
                               review_version=review_version, fidelity_version=fidelity_version,
                               pr_title=(meta or {}).get("title", "") or "",
                               file_list=sorted(per_file))
    return key, per_file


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


def _fidelity_packet_diff(git, review, review_diff: str) -> str:
    """diff.patch content: the branch diff after Phase 2's rebase (backlog#1771).

    `diff` is captured before the rebase and stays the carry-forward and cache input.
    The packet re-reads so diff.patch matches REVIEWED_TREE. A stacked review_diff is
    already a fresh read, so it is reused."""
    return git.diff_vs_base() if review.parent is None else review_diff


def _packet_conflict_paths(slug: str) -> list[str] | None:
    """Auto-resolved conflict paths for the fidelity packet (backlog#1771); None without a slug."""
    return None if not slug else conflict.read_autoresolved_list(slug.replace("/", "-"))


def _run_fidelity(llm, out_dir, worktree, git, gh, plan, diff, body, pr, master_sha,
                  reviewed_tree, live, log, res, before_remediation=None,
                  unresolved_conformance=(), meta_check_failures=(), scored_findings=(),
                  cache_rec=None, cache_version="", conflict_only=False, body_hash="",
                  state_dir=None, slug="", packet_diff: str | None = None):
    """Phase 5.5. Returns (verdict_word_or_None, error_kind_or_'').

    `before_remediation` runs once, before `build_packet()`, so Phase 4 results are
    available when the fidelity packet is built. It is set to None after the call.

    Replay fixtures that carry no canned `plan-fidelity-review` keep the historical
    synthetic READY, so the pre-Phase-5.5 trace corpus stays green; a fixture opts into
    the real path simply by canning that purpose.
    """
    plan_hash = _plan_hash(plan)
    diff_id = fidelity.diff_patch_id(diff)
    _own_diff = getattr(git, "own_change_diff", None)
    try:
        own_id = fidelity.own_change_id(_own_diff()) if callable(_own_diff) else ""
    except Exception:
        own_id = ""   # fail closed: an unreadable own-change diff never carries
    canned = getattr(llm, "canned", None)
    if not live and isinstance(canned, dict) and "plan-fidelity-review" not in canned:
        log("phase5.5 fidelity: replay fixture carries no verdict - synthetic READY")
        res.fidelity = {"verdict_1": "READY", "error_kind": None,
                        "shadow": fidelity.shadow_absent("replay-synthetic"),
                        "reviewed_tree": reviewed_tree,
                        "verdict_path": fidelity.verdict_path(pr),
                        "remediation_sha": None, "verdict_2": None,
                        "reviewed_tree_2": None,
                        "findings_round": 0,
                        "rounds": [], "rounds_completed": 0,
                        "backlog_issue_numbers": [],
                        "diff_id": diff_id, "own_id": own_id, "plan_hash": plan_hash, "models": []}
        return "READY", ""
    # Carry-forward: when the branch diff under review (by patch-id, so a clean rebase
    # onto a moved master still matches) and the plan behind it are both unchanged from
    # what the sticky already records a terminal verdict for, reuse that verdict instead
    # of re-spawning the pinned Opus reviewer. Every degraded
    # shape declines and the full review runs, so this can only ever remove a spawn,
    # never manufacture a verdict. The sticky read is live-only; the replay
    # short-circuit above requires `not live`, so the two paths never overlap.
    prior_sticky = None
    if live and pr:
        try:
            prior_sticky = gh.pr_sticky_body(pr)
        except Exception:
            prior_sticky = None
    carried, decline_reason = fidelity.carry_forward_predicate(
        prior_sticky, diff_id, plan_hash)
    # Second necessary condition: the local review-cache record must hold a clean,
    # un-remediated fidelity arm for this diff under the same harness/prompt version.
    reuse_diff = diff_id
    carry_reason = ""
    if not carried and decline_reason == "diff-changed" and conflict_only and cache_rec:
        # Proven conflict-only delta: the sticky and the arm were written for the
        # pre-rebase diff, which equals the cached diff id.
        reuse_diff = cache_rec["key"].get("diff_id", "")
        carried, decline_reason = fidelity.carry_forward_predicate(
            prior_sticky, reuse_diff, plan_hash)
        carry_reason = "conflict-only-delta" if carried else ""
    # Own-change arm: the full-context patch-id moved, but the branch's own changed lines
    # are byte-identical to the diff the reviewer judged (a master edit landed inside a
    # hunk's context window). Re-checks every strict arm against the reviewed diff.
    own_reason = ""
    if not carried and decline_reason == "diff-changed" and own_id:
        prior_diff, own_reason = fidelity.own_change_carry_diff(prior_sticky, own_id)
        if prior_diff:
            inner, inner_reason = fidelity.carry_forward_predicate(
                prior_sticky, prior_diff, plan_hash)
            if inner:
                carried, reuse_diff, carry_reason = inner, prior_diff, "own-change"
            else:
                own_reason = inner_reason
    elif not carried and decline_reason == "diff-changed":
        own_reason = "no-own-id"
    if carried:
        reuse_run = reviewcache.fidelity_reusable(cache_rec, cache_version, reuse_diff, plan_hash,
                                                 body_hash)
        if reuse_run is None:
            carried = None
            decline_reason = ("no-cache-record" if not cache_rec or not cache_rec.get("fidelity")
                              else "version-changed"
                              if (cache_rec.get("key") or {}).get("fidelity_version") != cache_version
                              or not cache_version
                              else "body-changed" if body_hash
                              and (cache_rec.get("fidelity") or {}).get("body_hash") != body_hash
                              else "cache-arm-unusable")
    if carry_reason == "own-change":
        cached_own = (((cache_rec or {}).get("fidelity") or {}).get("own_id", "") or "")
        if carried and cached_own != own_id:
            carried, decline_reason = None, "cache-own-id-mismatch"
        if not carried:
            own_reason, decline_reason, carry_reason = decline_reason, "diff-changed", ""
    # The sticky composed after a carry still quotes verdict_path(pr). If /tmp lost it,
    # carrying would overwrite the prior sticky's real excerpt and digest with
    # placeholders, so decline and let the full review regenerate the file.
    if carried and not fidelity.verdict_file_usable(fidelity.verdict_path(pr)):
        carried, decline_reason = None, "verdict-file-missing"
    if carried:
        res.reused_from["fidelity"] = reuse_run
        log(f"phase5.5 fidelity: review: carried forward (patch-id {diff_id[:12]})"
            + {"conflict-only-delta": " (conflict-only delta)",
               "own-change": f" (own-change match, reviewed {reuse_diff[:12]})"}
            .get(carry_reason, ""))
        res.fidelity = {"verdict_1": carried, "error_kind": None,
                        "reviewed_tree": reviewed_tree,
                        "verdict_path": fidelity.verdict_path(pr),
                        "remediation_sha": None, "verdict_2": None,
                        "reviewed_tree_2": None,
                        "findings_round": 0,
                        "rounds": [], "rounds_completed": 0,
                        "backlog_issue_numbers": [],
                        "diff_id": reuse_diff if carry_reason == "own-change" else diff_id,
                        "own_id": own_id, "plan_hash": plan_hash, "models": [],
                        "carried_forward": True,
                        "shadow": fidelity.carried_shadow(
                            ((cache_rec or {}).get("fidelity") or {}).get("shadow"), reuse_run),
                        **({"carry_reason": carry_reason} if carry_reason else {})}
        return carried, ""
    log(f"phase5.5 fidelity: review: full (carry-forward declined: {decline_reason})"
        f" diff-id={diff_id or '-'} own-id={own_id or '-'} own-arm={own_reason or '-'}")
    # Join Phase 4 before building the fidelity packet so phase4b_ran is truthful.
    if before_remediation is not None:
        before_remediation()
        before_remediation = None  # prevent double-call in the NOT READY guard below
    phase4b_ran = getattr(res, "phase4b_code_ran", False)
    _reviewed_head = getattr(res, "phase4b_reviewed_head", "")
    _findings = getattr(res, "findings", ()) or ()
    _lines = [f"- {f.path}:{f.line} (score {f.score or 0}) -- {(f.body or '')[:160]}"
              for f in _findings]
    if _reviewed_head:
        _lines.insert(0, f"reviewed_head: {_reviewed_head}")
    review_findings = "\n".join(_lines)
    try:
        packet = fidelity.build_packet(
            out_dir, master_sha, reviewed_tree, plan,
            packet_diff if packet_diff is not None else diff, body, pr,
            phase4b_ran=phase4b_ran, worktree=worktree or ".",
            review_findings=review_findings, shadow_request=True,
            conflict_resolved_paths=_packet_conflict_paths(slug),
            plan_text=_backed_amendments(gh, plan, pr, log, slug=slug)[1],
        )
    except HarnessError as e:
        log(f"phase5.5 fidelity: packet failed ({e.kind}) - verdict indeterminate")
        res.fidelity = {"verdict_1": None, "error_kind": e.kind,
                        "shadow": fidelity.shadow_absent(f"packet-error:{e.kind}"),
                        "reviewed_tree": reviewed_tree,
                        "verdict_path": fidelity.verdict_path(pr),
                        "remediation_sha": None, "verdict_2": None,
                        "reviewed_tree_2": None,
                        "findings_round": 0,
                        "rounds": [], "rounds_completed": 0,
                        "backlog_issue_numbers": [],
                        "diff_id": diff_id, "own_id": own_id, "plan_hash": plan_hash, "models": []}
        return None, e.kind
    delta_hit = fidelity_delta.attempt(
        llm, out_dir, worktree or ".", gh, plan, diff, body, pr, master_sha,
        reviewed_tree, live, log, state_dir=state_dir, slug=slug, plan_hash=plan_hash,
        diff_id=diff_id, cache_version=cache_version, phase4b_ran=phase4b_ran,
        review_findings=review_findings)
    if delta_hit is None:
        verdict, err = fidelity.review(llm, out_dir, worktree or ".", packet, pr,
                                       reviewed_tree=reviewed_tree,
                                       owner_section=owner_intent.seat_section(getattr(res, "slug", "") or ""))
        delta_info = {}
    else:
        verdict, err, delta_info = delta_hit
    log(f"phase5.5 fidelity: verdict={verdict or 'INDETERMINATE'}"
        + (f" error={err}" if err else "") + f" reviewed_tree={reviewed_tree[:12]}"
        + (" review_kind=delta" if delta_info else ""))
    res.fidelity = {"verdict_1": verdict, "error_kind": err or None,
                    "reviewed_tree": reviewed_tree,
                    "verdict_path": fidelity.verdict_path(pr),
                    "remediation_sha": None, "verdict_2": None,
                    "reviewed_tree_2": None,
                    "findings_round": 0,
                    "rounds": [], "rounds_completed": 0,
                    "backlog_issue_numbers": [],
                    "diff_id": diff_id, "own_id": own_id, "plan_hash": plan_hash, **delta_info}
    # Shadow-mode arming record (procedure 6f). Set after the wholesale replacement above;
    # nothing on the verdict, remediation or arming path reads it.
    res.fidelity["shadow"] = (
        fidelity.shadow_absent(f"review-error:{err}") if err
        else fidelity.read_shadow(fidelity.verdict_path(pr), source="verdict-1",
                                  reviewed_tree=reviewed_tree,
                                  plan_blind=not getattr(plan, "found", False)))
    # What code review the PR shows. `code_review_seen` reads the cache the one existing
    # comments fetch filled, so this adds no network call. `res.fidelity` was replaced
    # wholesale just above, so the key is set after it.
    seen = getattr(gh, "code_review_seen", None)
    res.fidelity["code_review"] = {
        "phase4b_ran": bool(phase4b_ran),
        "seen": (seen(pr) if (callable(seen) and live and pr) else None),
    }
    rounds = []
    current_verdict_path = fidelity.verdict_path(pr)
    # Verdict 1's file: the round loop advances current_verdict_path, so this is the only
    # handle on the first review's findings by compose time.
    verdict_path_1 = current_verdict_path
    final_verdict, final_err = verdict, err
    kept_all: list = []   # every finding this run kept, across rounds
    stray_base, stray = (_stray_master_merges(git, log) if final_verdict == "NOT READY"
                         else ("origin/master", []))
    for round_num in range(1, fidelity.MAX_FIDELITY_ROUNDS + 1):
        if final_verdict != "NOT READY":
            break
        head_before = git.head()
        model = _round_model(round_num)
        work = fidelity.build_work_list(current_verdict_path, unresolved_conformance,
                                        meta_check_failures,
                                        getattr(res, "scored_findings", ()) or scored_findings)
        work, withheld = _partition_unplanned(work, kept_all, worktree, git, gh, plan, master_sha,
                                              body, pr, res, log)
        rec = {"round": round_num, "model": model,
               "work_list_sizes": fidelity.work_list_sizes(work),
               "retries": 0, "outcome": None, "remediation_sha": None,
               "verdict": None, "reviewed_tree": None, "verdict_path": None,
               "review_kind": None, "recheck_fallback_reason": None}
        log(f"phase5.5 round {round_num}: model={model} work={rec['work_list_sizes']}")
        if stray:
            log(f"phase5.5 round {round_num}: history-shape stop -- stray origin/master "
                f"merge(s) {', '.join(s[:12] for s in stray)} in {stray_base}..HEAD; "
                "no remediation round can remove them")
            rec["outcome"] = history_shape.HISTORY_SHAPE_REASON
            res.fidelity["history_shape"] = {
                "base": stray_base, "merges": stray,
                "next_action": history_shape.next_action(git.branch(), stray_base, stray)}
            rounds.append(rec)
            res.fidelity["rounds"] = rounds
            break
        sha, terminal = None, False
        raw_before_round = ""  # pinned to attempt 0; used for the per-round restore
        gate_denial = ""  # set by a local-gate denial; fed to the retry's fixer
        _md_round_start = ""  # the Merge danger round-start body; empty reads as no line
        # The retry lives INSIDE the iteration, so a retry can never advance round_num
        # and the fixer spawn count stays bounded at 2 * MAX_FIDELITY_ROUNDS.
        for attempt in range(_MAX_ROUND_RETRIES + 1):
            outcome: dict = {}
            # Snapshot BEFORE the fixer runs, and compare against a second read after
            # it: the fixer edits the body with its own `gh pr edit` subprocess, so the
            # adapter never sees the write. Comparing the live body against this
            # function's `body` parameter instead would report a body-only round on
            # every PR whose body was edited by anything else since Phase 4 wrote it.
            raw_before = gh.pr_body_fresh()
            sig_before = _body_signature(raw_before)
            if attempt == 0:
                raw_before_round = raw_before
                _md_round_start = raw_before or ""
            try:
                sha = fidelity.remediate(
                    llm, git, out_dir, worktree or ".", packet, current_verdict_path,
                    master_sha, log=log,
                    commit=lambda msg: _commit_with_gate_fix(
                        git, worktree, msg, log, phase="phase5.5", llm=llm, res=res, ledger=True),
                    # The same retrying push Phase 2 and both Phase 7 pushes (BEHIND, ci-fix) use, so a master that
                    # moved during the review + fix span gets one clean rebase per
                    # attempt instead of ending the loop on the hook's
                    # "does not contain origin/master".
                    push=lambda: _push_with_gate_fix(git, log, "phase5.5", llm=llm,
                                                     worktree=worktree, out_dir=out_dir,
                                                     res=res, gh=gh,
                                                     pr=(pr if isinstance(git, LiveGit) else None)),
                    pr_number=pr, model=model, work_list=work, outcome=outcome,
                    withheld=withheld, prior_denial=gate_denial)
            except HarnessError as e:
                if raw_before_round and "## Manual Testing" in raw_before_round:
                    _live = gh.pr_body_fresh()
                    if _live:
                        _fixed, _rev = restore_manual_testing_section(_live, raw_before_round)
                        if _rev:
                            gh.pr_edit_body(pr, _fixed)
                            log(f"phase5.5 round {round_num}: reverted fixer edit to ## Manual Testing")
                if e.kind in ("push-failed", "remote-unreachable"):
                    raise
                # Keep the hook's own words: "local-gate" alone does not say which hook
                # said no.
                why = " ".join((e.detail or "").split())[:300]
                gate = (f" class={classify_local_gate_denial(e.detail or '')}"
                        if e.kind == "local-gate" else "")
                # A rebase conflict, a spent retry cap or a gate-path edit lands here
                # AFTER the commit: the fix exists locally and origin never saw it. Say
                # so, so the human (or the next run, whose Phase 2 rebases and pushes
                # whatever HEAD carries) knows the work is not lost. None of these kinds
                # ends the run — the PR is open and held.
                local = ""
                try:
                    if git.head() != head_before:
                        local = (f" - remediation commit {git.head()[:12]} is LOCAL and "
                                 "unpushed; the next bin/post-plan-now run ships it")
                except Exception:  # noqa: BLE001 - diagnostics must never mask the denial
                    pass
                log(f"phase5.5 round {round_num} attempt {attempt + 1}: remediation "
                    f"unavailable ({e.kind}){gate}"
                    + (f" - {why}" if why else "") + local
                    + (f" - drafted ADR {res.adr_path} is committed locally"
                       if res.adr_path else ""))
                if _gate_retry_ready(e, attempt, git=git, gh=gh, pr=pr,
                                     raw_before_round=raw_before_round,
                                     head_before=head_before, log=log,
                                     round_num=round_num):
                    gate_denial = _redact(e.detail or "")[-_GATE_DENIAL_TAIL_CHARS:]
                    rec["retries"] += 1
                    log(f"phase5.5 round {round_num}: local gate refused the fix - "
                        "retrying the fixer once with the gate output")
                    continue
                if e.kind in _TRANSIENT_ROUND_KINDS and attempt < _MAX_ROUND_RETRIES:
                    rec["retries"] += 1
                    continue
                rec["outcome"] = e.kind
                terminal = e.kind not in _TRANSIENT_ROUND_KINDS
                break
            if outcome.get("gate_reverted"):
                rec["gate_reverted"] = list(outcome["gate_reverted"])
                hold = res.fidelity.setdefault("gate_path_hold", [])
                for entry in outcome.get("gate_hold") or []:
                    if all(h.get("path") != entry.get("path") for h in hold):
                        hold.append(entry)
            if sha:
                rec["outcome"] = "committed"
                break
            raw_after = gh.pr_body_fresh()
            if raw_before and not raw_after:
                # `gh pr view` failures are swallowed by LiveGh._fetch_meta(), which
                # returns {} and so hands back "". A body that was non-empty and now
                # reads empty is therefore a failed fetch or a wiped body -- never a
                # fix worth re-reviewing. Fail loud and stop the run for a human.
                log(f"phase5.5 round {round_num}: PR body read back empty after "
                    f"remediation (was {len(raw_before)} chars) - treating as a failed "
                    f"fetch, not a body edit")
                rec["outcome"] = BODY_FETCH_FAILED_REASON
                terminal = True
                break
            if raw_before and _body_signature(raw_after) != sig_before:
                log(f"phase5.5 round {round_num}: body-only fix detected "
                    f"(no commit; PR body changed)")
                sha = BODY_ONLY_SHA
                rec["outcome"] = BODY_ONLY_SHA
                break
            reason = outcome.get("reason", "none")
            if reason in _TRANSIENT_ROUND_REASONS and attempt < _MAX_ROUND_RETRIES:
                rec["retries"] += 1
                continue
            rec["outcome"] = reason
            terminal = reason not in _TRANSIENT_ROUND_REASONS
            break
        rounds.append(rec)
        res.fidelity["rounds"] = rounds
        if not sha and raw_before_round and "## Manual Testing" in raw_before_round:
            _live = gh.pr_body_fresh()
            if _live:
                _fixed, _rev = restore_manual_testing_section(_live, raw_before_round)
                if _rev:
                    gh.pr_edit_body(pr, _fixed)
                    log(f"phase5.5 round {round_num}: reverted fixer edit to ## Manual Testing")
        if terminal:
            break
        if not sha:
            # Transient budget spent. The next round runs the stronger model under the
            # same cap; it does not extend it.
            continue
        # pr_body_fresh, never pr_body: the Phase 4 write at runner.py:446 leaves
        # _body_override set, so pr_body() here would hand back the harness's own copy
        # and silently overwrite whatever the remediation agent edited on GitHub.
        live_body = gh.pr_body_fresh() or body
        # The Manual Testing section is runner-owned and is the arming gate's input.
        # A fixer that rewords or drops it gets reverted here (#2489).
        live_body, restored = restore_manual_testing_section(live_body, raw_before_round)
        if restored:
            log(f"phase5.5 round {round_num}: reverted fixer edit to ## Manual Testing")
        body = strip_change_blocks(live_body)
        body = _apply_backlog_closes(body, plan, log)
        body = _upsert_no_adr_markers(body, plan)
        # Re-derived on the post-round diff: a remediation commit can add a one-way trigger,
        # and a fixer that drops the line would otherwise hold condition (18) as MISSING.
        body = _merge_danger_body(body, worktree, git.diff_vs_base(), log,
                                  f"phase5.5 round {round_num}",
                                  state_dir=(state_dir if (live or state_dir is not None) else None),
                                  slug=slug, round_start_body=_md_round_start)
        gh.pr_edit_body(pr, body)
        # sha is either a real commit sha or BODY_ONLY_SHA. fidelity.re_review()'s only
        # test of it is `if not remediation_sha: return None, None, None`, so a non-empty
        # sentinel passes unchanged and the re-review runs against the same diff plus the
        # edited body. Its context block then reads "REMEDIATION_COMMIT: body-only",
        # which is the accurate label for a round that produced no commit. This is why
        # fidelity.re_review() needs no signature change.
        v_n = tree_n = path_n = None
        review_kind, recheck_reason = "full", None
        if sha == BODY_ONLY_SHA and _kept_scope_only_round(current_verdict_path, kept_all):
            rec["outcome"] = KEPT_SCOPE_ONLY_OUTCOME
            rec["review_kind"] = "skipped"
            rec["remediation_sha"] = str(sha)
            # The verdict stands unchanged, so review_items reads the prior verdict file for
            # this round and holdrepeat sees the kept-scope-only blockers.
            rec["verdict_path"] = current_verdict_path
            res.fidelity["rounds_completed"] = sum(1 for r in rounds if r["remediation_sha"])
            log(f"phase5.5 round {round_num}: body-only round left only kept unplanned-scope "
                f"blockers; re-review skipped. "
                f"{holdrepeat.owner_only_message(bool(getattr(plan, 'found', False)))}")
            break  # kept-scope-only: skip re-review
        if sha == BODY_ONLY_SHA:
            prior_body = _prior_packet_body(out_dir, round_num)
            if prior_body is None:
                recheck_reason = "prior-body-missing"
            else:
                v_n, tree_n, path_n, recheck_reason = fidelity.body_recheck(
                    llm, git, out_dir, worktree or ".", plan, master_sha, body, prior_body,
                    pr, current_verdict_path, name_status_text(git.diff_vs_base()),
                    res.fidelity.get("plan_hash"), _plan_hash(plan),
                    round_num=round_num, log=log)
                if v_n is not None:
                    review_kind = "body-recheck"
            if v_n is None:
                log(f"phase5.5 round {round_num}: body recheck fell back to full "
                    f"re-review ({recheck_reason})")
        for rr_attempt in range(_MAX_ROUND_RETRIES + 1 if v_n is None else 0):
            v_n, tree_n, path_n = fidelity.re_review(
                llm, git, out_dir, worktree or ".", plan, master_sha, body, pr, sha,
                current_verdict_path, round_num=round_num, shadow_request=True, log=log,
                owner_section=owner_intent.seat_section(getattr(res, "slug", "") or ""))
            if v_n is not None:
                break
            # Count the extra attempt, never the first one, so retries stays the
            # number of re-runs and matches the fixer-side counter.
            if rr_attempt < _MAX_ROUND_RETRIES:
                rec["retries"] += 1
            log(f"phase5.5 round {round_num}: re-review indeterminate "
                f"(attempt {rr_attempt + 1}/{_MAX_ROUND_RETRIES + 1})")
        rec.update({"remediation_sha": str(sha), "verdict": v_n,
                    "reviewed_tree": tree_n, "verdict_path": path_n,
                    "review_kind": review_kind, "recheck_fallback_reason": recheck_reason})
        if v_n is None:
            rec["outcome"] = "re-review-indeterminate"
        # Truthiness, never sha-shape: a body-only round records BODY_ONLY_SHA here and
        # counts, because a round that cleared a finding is a completed round whether the
        # fix landed in the tree or in the PR body.
        res.fidelity["rounds_completed"] = sum(1 for r in rounds if r["remediation_sha"])
        res.fidelity["remediation_sha"] = str(sha)
        res.fidelity["verdict_2"] = v_n
        res.fidelity["reviewed_tree_2"] = tree_n
        # A body-recheck round never changes the tree, so the prior Opus shadow stands.
        if review_kind == "full" and path_n:
            res.fidelity["shadow"] = fidelity.read_shadow(
                path_n, source=f"round-{round_num}", reviewed_tree=tree_n,
                plan_blind=not getattr(plan, "found", False))
        log(f"phase5.5 round {round_num}: model={model} retries={rec['retries']} "
            f"outcome={rec['outcome']} sha={str(sha)[:12]} "
            f"verdict={v_n or 'INDETERMINATE'}")
        log(f"phase5.5 round {round_num}: review_kind={review_kind}")
        if v_n is None:
            break
        final_verdict, final_err = v_n, ""
        current_verdict_path = path_n
        # The sticky quotes its findings and builds its merge digest from
        # fid["verdict_path"], so it has to move with current_verdict_path. Both advance
        # BELOW the indeterminate break, which is what keeps an empty re-review file from
        # becoming the source. Left pinned to verdict 1, the comment lists findings this
        # round already cleared, under a **Re-reviewed tree:** line that contradicts them.
        res.fidelity["verdict_path"] = path_n
        res.fidelity["findings_round"] = round_num
    # The last re-review may name a change no round partitioned, and a fixer may have
    # dropped the block. Both need the declaration before arming reads the body. A verdict
    # that is not NOT READY yields no work here, and the earlier kept items still declare.
    _partition_unplanned(fidelity.build_work_list(current_verdict_path), kept_all, worktree,
                         git, gh, plan, master_sha, body, pr, res, log)
    res.fidelity["review_items"] = [
        {**fidelity.verdict_items(verdict_path_1), "remediation_sha": None}
    ] + [
        {**fidelity.verdict_items(r.get("verdict_path") or ""),
         "remediation_sha": r.get("remediation_sha")}
        for r in rounds
    ]
    res.fidelity["models"] = [r["model"] for r in rounds]
    # Notes come from whichever review produced the final verdict: the initial one or
    # a re-review round. current_verdict_path tracks that review's verdict file.
    if final_verdict == "READY WITH NOTES":
        notes = fidelity.extract_notes(llm, current_verdict_path, log=log, pr_number=pr)
        note_findings = fidelity.pr_copy_round_findings(notes) if pr else None
        if note_findings is not None:
            v_notes, path_notes = _notes_body_round(
                llm, git, gh, out_dir, worktree, plan, master_sha, pr, res,
                current_verdict_path, note_findings, len(rounds) + 1, log)
            if v_notes == "READY":
                final_verdict = "READY"
                current_verdict_path = path_notes
                # Arming reads verdict 2 (tree-gated) over verdict 1, so a READY here
                # has to land in the verdict-2 slots the way a re-review round's does.
                res.fidelity["verdict_2"] = v_notes
                res.fidelity["reviewed_tree_2"] = fidelity.read_reviewed_tree(path_notes)
                res.fidelity["verdict_path"] = path_notes
                res.fidelity["review_items"].append(
                    {**fidelity.verdict_items(path_notes), "remediation_sha": BODY_ONLY_SHA})
                log("phase5.5 notes round: every pr-copy note resolved; verdict READY")
                _mark_notes_round_remediation(res.fidelity)
        if final_verdict == "READY WITH NOTES":
            filed_notes: list = []
            nums = fidelity.file_note_issues(gh, notes, pr, log=log, filed=filed_notes)
            res.fidelity["filed_notes"] = filed_notes
            res.fidelity["backlog_issue_numbers"] = nums
            log(f"phase5.5 notes: {len(notes)} extracted, {len(nums)} backlog issues filed")
    fidelity_delta.record_outcome(state_dir, slug, res.fidelity, pr_number=pr,
                                  run_id=os.path.basename(os.path.normpath(out_dir)),
                                  version=cache_version, diff=diff,
                                  final_tree=git.head_tree(), log=log)
    return final_verdict, final_err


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
    # The shadow record is finalized on a copy, so the live `res` never changes. `_finish`
    # runs on every exit path, so a run that never reached Phase 5.5 records not-reached.
    fid = dict(res.fidelity or {})
    fid[fidelity.SHADOW_KEY] = fidelity.finalize_shadow(fid.get(fidelity.SHADOW_KEY), res.arm)
    shadow_line = fidelity.shadow_audit_line(fid[fidelity.SHADOW_KEY])
    stored = dataclasses.replace(
        res,
        error=_redact(res.error) if res.error else res.error,
        fidelity=fid,
        audit=[_redact(ln) for ln in res.audit + [shadow_line]],
    )
    with open(os.path.join(out_dir, "result.json"), "w") as fh:
        fh.write(stored.to_json())
    with open(os.path.join(out_dir, "audit.log"), "w") as fh:
        fh.write("\n".join(stored.audit) + "\n")
    return res


# Deterministic walls a full skill re-run cannot climb — see exit_code_for. A
# subprocess-timeout is one too: the skill re-run would hang on the same step.
_FAIL_CLOSED_KINDS = ("rebase-conflict", "local-gate", "remote-head-diverged",
                      "llm-usage-limit", "llm-auth-expired",
                      "usage-pause-unconfirmed", "usage-pause-dirty", "base-resolve",
                      SUBPROCESS_TIMEOUT, PRECOMMIT_HANG)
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


def _reported_gate_class(res: RunResult) -> str:
    """Gate class for REPORTING (verdict_line, human_block). Never use it to branch on remediation.

    `res.error` is `"local-gate: " + detail[:800]`, so a long byte-budget denial loses the
    hook's trailing `Trim the rule(s) above` line and classifies `unknown`. `error_output_tail`
    keeps the last 4000 chars. Upgrade ONLY `unknown` -> `byte-budget`: its _GATE_REMEDY text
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
        skill session. Five kinds land here. `rebase-conflict` — a stacked-branch
        rebase a human must judge. `local-gate` — a pre-commit/pre-push hook denial
        (ADR trigger, stale doc, rules byte budget). `remote-head-diverged`: the PR
        branch was rewritten on GitHub with content the harness did not produce; a
        skill re-run would re-rebase and push over it. `llm-usage-limit`: the Claude
        CLI returned a session/rate/API limit message; a skill re-run would hit the
        same wall immediately. `llm-auth-expired`: the Claude CLI login expired; the
        skill re-run uses the same login. All five are deterministic walls the ~1M-token skill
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

_REDACT_RULES = (
    (re.compile(r"(?i)\b([a-z][a-z0-9+.-]*://)[^/\s@]+@"), r"\1***@"),
    (re.compile(r"\b(?:ghp|gho|ghu|ghs|ghr)_[A-Za-z0-9]{20,}"), "***"),
    (re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"), "***"),
    (re.compile(r"(?i)\b(bearer\s+)[A-Za-z0-9._~+/=-]+"), r"\1***"),
)
_STAGE_RE = re.compile(r"\b(phase\d+(?:\.\d+)?[a-z]?)\b")


def _redact(text: str) -> str:
    """Strip credentials from text that is about to reach the RESULT line, block, or DM."""
    for pattern, repl in _REDACT_RULES:
        text = pattern.sub(repl, text)
    return text


def _error_tail(text: str | None) -> list[str]:
    """Last few non-empty lines of `text`, redacted and bounded. Hooks and git print
    the deciding line last, so the tail (not the head) is what a reader needs."""
    lines = [" ".join(ln.split()) for ln in _redact(text or "").splitlines()]
    lines = [ln for ln in lines if ln][-_TAIL_LINES:]
    lines = [ln if len(ln) <= _TAIL_LINE_LEN else "…" + ln[-(_TAIL_LINE_LEN - 1):]
             for ln in lines]
    while len(" ".join(lines)) > _TAIL_MAX and len(lines) > 1:
        lines.pop(0)
    if lines and len(lines[0]) > _TAIL_MAX:
        lines[0] = "…" + lines[0][-(_TAIL_MAX - 1):]
    return lines


def _cmd_text(cmd: str | None) -> str:
    """Redacted, flattened command, cut to its head (the subcommand comes first)."""
    flat = " ".join(_redact(cmd or "").split())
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
    if res.error_kind in ("rebase-conflict", "remote-head-diverged", "llm-usage-limit",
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
        why = "A rule file under .claude/rules is over its size limit."
        paths = _over_budget_paths(err)
        steps = ["Trim the file(s) above, or move detail into a *-detail.md file next to it",
                 "bin/check-rules-byte-budget"]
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
                 f"instead, run: git reset --hard origin/{b})"]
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
    if key in ("unknown", "remote-head-diverged"):
        detail.append(f"Stopped during: {_stage_of(res)}")
    if res.stacked_child_restart:
        detail.append(f"Stacked child: {res.stacked_child_restart}")
    if key in ("unknown", "gate-unknown", "remote-head-diverged"):
        if cmd:
            detail.append(f"Command: {cmd}")
        src = res.error_output_tail or err
        if key == "remote-head-diverged" and src.startswith("remote-head-diverged: "):
            src = src[len("remote-head-diverged: "):]
        tail = _error_tail(src)
        if tail:
            detail.append("Evidence:" if key == "remote-head-diverged" else "Last error lines:")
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
            clean = "".join(ch for ch in " ".join(res.conflict_fix_summary.split()) if ch.isprintable())[:300]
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
        log(f"phase2: plain-path decline -- {(e.detail or '')[:600]}")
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
                      state_dir, plan, gh=None) -> dict:
    """Merge origin/master, lease-push, refresh the record on an unchanged patch-id.
    Returns the rebase_only record. Sets no terminal."""
    pre_pid = fidelity.diff_patch_id(diff)
    pre_head = git.head()
    log(f"phase2 rebase-only: prior hold {{{hold}}} is human-only; merging origin/master, no review")
    sha, rebase_line = _phase2_rebase(git, res, log)   # conflict resolver + LOST-hunk proof inside
    post_pid = fidelity.diff_patch_id(git.diff_vs_base())
    noop = sha == pre_head
    pushed = False
    if not noop:
        pushed = bool(_push_with_lease_retry(git, log, "rebase-only", pr=pr, worktree=worktree))
    if live and gh is not None:  # approved-diff rebase-only
        _approved_diff_check(gh, git, log, res, worktree=worktree, pr=pr,
                             context="after a rebase-only run", may_carry=False)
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
            "record_refreshed": refreshed, "rebase_line": rebase_line}


def _rebase_only(res, git, pr, hold, worktree, diff, log, out_dir, *, slug, live, state_dir, plan,
                 gh=None):
    """Merge origin/master, push, and stop: no review, no sticky, never armed."""
    ro = _rebase_only_push(git, pr, hold, worktree, diff, log, out_dir, res, slug=slug,
                           live=live, state_dir=state_dir, plan=plan, gh=gh)
    res.pr_number = pr
    res.rebase_only = ro
    log(f"phase2 rebase-only: {ro['rebase_line']}; pushed={ro['pushed']} noop={ro['noop']} "
        f"patch_id_unchanged={bool(ro['pre_patch_id']) and ro['pre_patch_id'] == ro['post_patch_id']}")
    res.terminal = TerminalState.REBASED_HELD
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


def _red_ci_kept_text(pr) -> str:
    """The covered-approval notice. The rescue ran ci-fix only after it saw auto-merge off."""
    return ("Your approval still covers the diff, so this run did not turn auto-merge off. "
            "Auto-merge was off when ci-fix started. To arm it: "
            f"bin/owner-approve {pr} --finish --detach. ")


def _red_ci_unreviewed_body(commits, where: str, arm_kept: bool = False, pr=None) -> str:
    """The notice body; `where` is "the sticky comment's" or "this comment's"."""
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
            + ("\n\n" + _red_ci_kept_text(pr) if arm_kept
               else "\n\nThis PR stays held. Auto-merge was not armed. ")
            + "The next post-plan cycle runs a full review.")


def _red_ci_mark_sticky(gh, log, pr, block) -> None:
    """Insert block above the verdict sticky's audit trail. Every existing line stays."""
    try:
        lines = (gh.pr_sticky_body(pr) or "").splitlines()
        if RED_CI_STICKY_ANCHOR not in lines:
            log("phase7 red-ci-rescue: sticky not marked (no sticky or no audit trail)")
            return
        at = len(lines) - 1 - lines[::-1].index(RED_CI_STICKY_ANCHOR)
        lines[at:at] = block.splitlines() + [""]
        gh.pr_sticky_verdict(pr, "\n".join(lines) + "\n")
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


def _red_ci_notice(gh, log, slug, pr, info) -> None:
    """After ci-fix ran: a comment and a sticky block when it pushed commits, one DM always."""
    commits = list(info.get("ci_fix_commits") or [])
    if commits:
        try:
            gh.post_review_summary(pr, RED_CI_UNREVIEWED_TITLE,
                                   _red_ci_unreviewed_body(commits, "the sticky comment's",
                                                           bool(info.get("arm_kept")), pr))
        except (HarnessError, OSError, subprocess.SubprocessError):
            log("phase7 red-ci-rescue: unreviewed-commits comment not posted")
        block = ("### " + RED_CI_UNREVIEWED_TITLE + "\n\n"
                 + _red_ci_unreviewed_body(commits, "this comment's",
                                           bool(info.get("arm_kept")), pr))
        _red_ci_mark_sticky(gh, log, pr, block)
    final = info.get("final_ci_exit")
    if final == 0:
        ci = "green"
    elif final is None:
        ci = "unknown (the loop stopped early)"
    else:
        ci = f"still red ({final})"
    local = list(info.get("ci_fix_local_commits") or [])
    held = (_red_ci_kept_text(pr)
            if info.get("arm_kept") else "The PR stays held and auto-merge is not armed. ")
    msg = (f"red-CI rescue on {slug} PR #{pr}: rebased onto origin/master, then ci-fix ran "
           "with no review.\n"
           f"CI after ci-fix: {ci}\n")
    if local:
        msg += f"ci-fix commits not pushed, local to the worktree only ({len(local)}):\n"
        msg += "".join(f"  {c}\n" for c in local)
    if commits:
        msg += f"Unreviewed ci-fix commits ({len(commits)}):\n"
        msg += "".join(f"  {c}\n" for c in commits)
        msg += held + "The next post-plan cycle runs a full review.\n"
    else:
        msg += "ci-fix pushed no commits.\n"
        msg += held + "The next post-plan cycle runs the full path.\n"
    msg += f"  {HOLD_REPEAT_PR_URL}{pr}"
    if not _dm(msg):
        log("phase7 red-ci-rescue: DM not sent")


def _red_ci_rescue(res, git, gh, llm, pr, hold, worktree, diff, log, out_dir, *, slug, live,
                   state_dir, plan, mode, fixture, run_started):
    """Rebase and push like rebase-only, wait for CI, and run ci-fix alone when a check
    other than human-signoff is red after every check settled. Never reviews, never arms;
    every branch ends REBASED_HELD with its name in res.red_ci_rescue["outcome"]."""
    log(f"phase2 red-ci-rescue: prior hold {{{hold}}} is owner-only or human-only; "
        "rebasing, no review")
    ro = _rebase_only_push(git, pr, hold, worktree, diff, log, out_dir, res, slug=slug,
                           live=live, state_dir=state_dir, plan=plan, gh=gh)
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
    info["final_ci_exit"] = None

    def cleanup():
        info["ci_fix_ran"] = True
        if live and _owner_arm_stays(gh, git, log, worktree=worktree, pr=pr, res=res):
            info["arm_kept"] = True  # this run left auto-merge alone; it was off before ci-fix
        else:
            gh.pr_disable_auto_merge(pr)  # red-CI rescue disarm
        local_head = git.head()
        pushed_head = _pushed_head(git, worktree, local_head)
        master = _merge_target(git)
        info["ci_fix_commits"] = _first_parent_commits(worktree, pre_fix, pushed_head,
                                                       master=master)
        info["ci_fix_local_commits"] = _first_parent_commits(worktree, pushed_head,
                                                             local_head, master=master)
        res.red_ci_rescue = info
        _red_ci_notice(gh, log, slug, pr, info)

    global _active_rescue_cleanup
    _active_rescue_cleanup = cleanup
    try:
        sha, outcome = _ci_fix_loop(
            git, gh, llm, log, res, worktree=worktree, pr=pr, sha=sha, outcome=outcome,
            out_dir=out_dir, mode=mode, fixture=fixture, run_started=run_started,
            md_state_dir=_state_dir(out_dir, live, state_dir), slug=slug)
        info["final_ci_exit"] = outcome.exit_code
    finally:
        # Cleared only after cleanup returns, so a SIGTERM mid-cleanup runs it again:
        # a repeated notice is better than a lost one.
        try:
            cleanup()
        finally:
            _active_rescue_cleanup = None
    return end("ci-fixed" if outcome.exit_code == 0 else "ci-fix-failed")


def _early_hold_repeat(res, plan, conf_files, slug, out_dir, live, state_dir, log, *,
                       diff_body: str = "", worktree: str = "") -> bool:
    """Decline before any LLM call when condition 3's MISSING set or an UNREALISED-ASSERTION-only set repeats the prior hold.

    True means `res` now carries the HOLD_REPEAT_DECLINED terminal and the caller
    returns. Fail-open: any exception, POSTPLAN_FORCE=1, POSTPLAN_STATE_CHANGED=1, no plan, or no matching
    record returns False and the run proceeds. Never touches res.pr_number or res.arm.
    """
    if os.environ.get("POSTPLAN_FORCE") == "1":
        log("phase2 early hold-repeat: skipped (POSTPLAN_FORCE=1)")
        return False
    if os.environ.get("POSTPLAN_STATE_CHANGED") == "1":
        log("phase2 early hold-repeat: skipped (POSTPLAN_STATE_CHANGED=1)")
        return False
    if not (live or state_dir is not None) or not (plan and plan.found):
        return False
    try:
        hr_dir = _state_dir(out_dir, live, state_dir)
        items = conformance.early_missing_items(plan, conf_files)
        reason = holdrepeat.early_repeat_reason(hr_dir, slug, items)
        kind = "MISSING"
        head, tokens = "", frozenset()
        if reason is None:
            note = "no unrealised hold"
            if worktree and holdrepeat.unrealised_only_parts(hr_dir, slug):
                if not heldmarker._fetch_master(worktree):
                    note = "fetch failed"
                else:
                    reason, note, tokens = holdrepeat.early_unrealised_repeat(
                        hr_dir, slug, items, plan_path=plan.path,
                        diff_body=diff_body, worktree=worktree)
            if reason is None:
                if note == "no unrealised hold":
                    log(f"phase2 early hold-repeat: proceed ({len(items)} MISSING item(s))")
                else:
                    log(f"phase2 early hold-repeat: proceed ({len(items)} MISSING item(s); "
                        f"unrealised: {note})")
                return False
            kind = "UNREALISED-ASSERTION"
            head = holdrepeat.head_sha(worktree)
        rec = holdrepeat.load_record(hr_dir, slug) or {}
        key = rec.get("structural_key") or ""
        try:  # suppression is advisory: a marker failure must never undo the decline
            marker = heldmarker.write(
                hr_dir, slug, plan_path=plan.path,
                head_sha=head, missing_tokens=tokens,
                now=datetime.datetime.now(datetime.timezone.utc).isoformat())
        except Exception:  # noqa: BLE001
            marker = None
        marker_path, marker_new = marker if marker else ("", False)
        dm_sent = False
        if key and (rec.get("dm_sent_key") != key or marker_new):
            fix_line = ("Fix the missing files, or re-fire with:\n" if kind == "MISSING"
                        else "Push a test that realises these matrix rows, or re-fire with:\n")
            until = (" this slug until the plan file or this hold changes.\n" if kind == "MISSING"
                     else " this slug until the plan file, the branch head or this hold changes.\n")
            msg = (f"post-plan declined before spending tokens: {slug}\n"
                   f"Same hold as last run: {reason}\n"
                   f"{fix_line}"
                   "  bin/post-plan-now --force")
            if marker_path:
                msg += ("\nScheduled re-runs (bin/pr-cycle, bin/post-plan-fleet, automouse) now skip"
                        f"{until}"
                        f"Marker: {marker_path}\n"
                        "To clear it: edit the plan, or delete the marker file."
                        " bin/post-plan-now --force bypasses it for one run.")
            dm_sent = _dm(msg)
            if dm_sent:
                holdrepeat.mark_dm_sent(hr_dir, slug, key)
        res.terminal = TerminalState.HOLD_REPEAT_DECLINED
        res.hold_repeat = {"early_decline": True, "reason": reason,
                           "structural_key": key,
                           "repeat_count": rec.get("repeat_count") or 0,
                           "dm_sent": dm_sent, "marker": marker_path}
        log(f"phase2 early hold-repeat: DECLINED, same {kind} set as last hold "
            f"({reason}) dm={'sent' if dm_sent else 'skipped'} "
            f"marker={'written' if marker_path else 'skipped'}")
        return True
    except Exception as exc:  # fail-open: a bug here must only cost tokens
        log(f"phase2 early hold-repeat: skipped ({exc})")
        return False


def _record_hold_repeat(res, decision, slug, worktree, state_dir, log) -> dict | None:
    """Advisory only: never raises, never reads or writes res.arm."""
    try:
        fp = _hold_fingerprint(res.plan, worktree)
        obs = holdrepeat.observe(state_dir, slug, armed=decision.armed,
                                 conditions=decision.conditions, fingerprint=fp,
                                 fidelity=getattr(res, "fidelity", None),
                                 pr=res.pr_number,
                                 now=datetime.datetime.now(datetime.timezone.utc).isoformat())
        out = {"action": obs.action, "key": obs.key,
               "repeat_count": obs.repeat_count, "reasons": obs.reasons, "dm": ""}
        if obs.action in ("cleared", "recorded"):
            heldmarker.clear(state_dir, slug)  # new key or no hold: the marker no longer describes this hold
        if obs.action == "repeat-dm":
            ok = _send_hold_repeat_dm(slug, res.pr_number, obs)
            out["dm"] = "sent" if ok else "failed"
            if ok:
                holdrepeat.mark_dm_sent(state_dir, slug, obs.key)
        elif obs.action == "repeat-silent":
            out["dm"] = "already-sent"
        log(f"phase6.5 hold-repeat: {obs.action} x{obs.repeat_count} dm={out['dm'] or '-'}")
        return out
    except Exception as exc:  # advisory; a bug here must not change the run
        log(f"phase6.5 hold-repeat: skipped ({exc})")
        return None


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


def _send_hold_repeat_dm(slug, pr, obs) -> bool:
    """DM the operator once per repeated structural hold. True only on exit 0.

    When every named reason is one only a human clears (holdrepeat.HUMAN_ONLY_CONDITIONS),
    the DM says the PR waits on the owner's approval and gives no --force advice.
    """
    reasons = "; ".join(f"({n}) {reason}" for n, _name, reason in obs.reasons)
    head = (f"post-plan held twice on the same reason: {slug} PR #{pr if pr else 'none'}\n"
            f"Repeated hold (run {obs.repeat_count}): {reasons}\n")
    nums = {n for n, _name, _reason in obs.reasons}
    if nums and nums <= holdrepeat.HUMAN_ONLY_CONDITIONS:
        link = f"{HOLD_REPEAT_PR_URL}{pr}" if pr else "no PR number recorded"
        msg = (head
               + "This PR is waiting on your approval. Only you can clear these reasons:\n"
               + f"  {link}\n"
               + "A re-run of post-plan will not clear them.")
    else:
        msg = (head
               + "The next re-run with the same plan, diff, and harness will be declined\n"
               + "before it spends tokens. Fix the reason, or re-fire with:\n"
               + "  bin/post-plan-now --force")
    return _dm(msg)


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


def _history_shape_note(res: RunResult) -> str:
    """Display-only RESULT-line suffix carrying the Phase 5.5 history-shape next action."""
    hs = (res.fidelity or {}).get("history_shape")
    if not hs:
        return ""
    text = " ".join(_redact(hs["next_action"]).split())
    if len(text) > HOLD_REASONS_CAP:
        text = text[:HOLD_REASONS_CAP - 1] + "…"
    return f" history-shape={text}"


def _hold_reasons_note(res: RunResult) -> str:
    """Display-only RESULT-line suffix ` hold=(7) reason; (8) reason` for a held run.
    Same text as the audit.log `phase6.5: HELD` line, flattened, redacted, capped."""
    arm = res.arm
    if arm is None or arm.armed or not arm.holds:
        return ""
    text = "; ".join(f"({c.number}) {c.reason or c.name}" for c in arm.holds)
    text = " ".join(_redact(text).split())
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
        s = " ".join((s or "").split())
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
                    f"opened. {detail}{drafted} {_GATE_REMEDY[gate_class]}")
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
        if res.error_kind == "usage-pause-dirty":
            detail = _flat(res.error or "")
            return (f"RESULT: post-plan BLOCKED — usage gate paused a tooled edit mid-run; "
                    f"ERROR terminal=failed kind=usage-pause-dirty. "
                    + (f"{detail} " if detail else "")
                    + "Inspect `git status` in the worktree, then re-run bin/post-plan-now.")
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
    tail += _history_shape_note(res)
    return (f"RESULT: post-plan complete — terminal={res.terminal.value} "
            f"auto-merge={armed}{pr}{tail} findings={len(res.findings)}"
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
    args = ap.parse_args()
    if args.mode == "prefire-review":
        return _run_prefire_review(args)
    if args.live and args.mode != "isolated":
        ap.error("--live is only valid with --mode isolated")
    if args.plan and args.mode != "isolated":
        ap.error("--plan is only valid with --mode isolated")
    if args.rebase_only and not args.live:
        ap.error("--rebase-only is only valid with --live")
    if args.red_ci_rescue and not args.live:
        ap.error("--red-ci-rescue is only valid with --live")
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
              rebase_only=args.rebase_only, red_ci_rescue=args.red_ci_rescue)
    t = ledger.totals()
    rc = exit_code_for(res)
    rc = _settle_pause_marker(res, rc)
    if rc != PAUSE_EXIT:
        usage_pause.ledger_clear()
    # First harness line (the launcher may write a `started` line above it), so
    # bin/watch-run can terminate on it without waiting for the launchd label to disappear.
    print(verdict_line(res, rc, _pull_url_base(args.worktree)))
    write_blocked_ship(args.out, res, rc, args.worktree)
    print(f"terminal={res.terminal.value} phase5={res.phase5} "
          f"armed={bool(res.arm and res.arm.armed)} findings={len(res.findings)}")
    print(f"llm: {t['llm_invocations']} calls, {t['gross_tokens']} gross tok, "
          f"{t['non_cached_tokens']} non-cached tok, ${t['cost_usd']}, {t['wall_seconds']}s")
    print(f"outputs: {args.out}/result.json, {args.out}/audit.log, {args.out}/actions.jsonl")
    print(f"usage-gate: {'on' if usage_pause.context_from_env()[0] else 'off'}")
    return rc


if __name__ == "__main__":
    sys.exit(main())

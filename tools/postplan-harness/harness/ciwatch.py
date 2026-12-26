"""Phase 7 — CI watch, compiled.

Live mode runs `gh pr checks <pr> --watch --interval 60` (exit 0 = green,
8 = failures) — a single blocking subprocess, no model in the loop. Replay
derives the recorded terminal outcome from the trace's captured snapshots/watch
output.
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import threading
import time
from dataclasses import dataclass, field

from harness import gitutil, public_cut, review_done

FAIL_STATE = re.compile(r'"state"\s*:\s*"FAILURE"')
FAIL_TEXT = re.compile(r"\bfail(ing|ed)?\b", re.I)
PASS_TEXT = re.compile(r"\ball checks (have )?pass|successful\b", re.I)

# Checks that are red by design and say nothing about the code. `human-signoff`
# (ADR-0062) fails a PR whose diff changes a UI path or a visual-regression
# gallery (bin/lib/ui-change-classifier.sh) until a human applies the
# `human-approved` label. It never reads the title. armable.py already reports
# that as a hold. Counting it here made every such run report "CI failed"
# before any real check had settled. GitHub's
# required-check rule still blocks the merge; this only stops the CI verdict
# from claiming a code failure.
IGNORED_CHECKS = frozenset({"human-signoff"})

HEAD_CHECK_INTERVAL = 300  # seconds between head checks during the background watch
HEAD_MOVE_RESTART_CAP = 3  # head-changed restarts watch_or_reuse follows before holding
# How the All checks settled status says "checks green, /pr-review still owed or held".
REVIEW_PREFIXES = (review_done.REVIEW_WAIT_PREFIX, review_done.REVIEW_HOLD_PREFIX)
REVIEW_WAIT_PROBE_SECS = 300  # seconds between review-wait probes during a --watch
WATCH_INTERVAL = 60  # seconds between gh refreshes in every --watch; each refresh is one GraphQL query (gh default 10)


class _HeadChanged(Exception):
    """Raised by _communicate_watching_head when the remote head has moved mid-watch."""
    def __init__(self, remote_sha: str):
        self.remote_sha = remote_sha
        super().__init__(remote_sha)


class _ReviewWait(Exception):
    """Raised mid-watch when only the All checks settled review wait is pending."""
    def __init__(self, description: str):
        self.description = description
        super().__init__(description)


def _communicate_watching_head(bg: "BackgroundWatch", proc, budget: float):
    """communicate() wrapper that polls the remote head and the review wait."""
    end = time.time() + budget
    last_probe, waited = time.time(), 0.0
    while True:
        left = max(min(end - time.time(), budget - waited), 0.1)
        chunk = max(min(REVIEW_WAIT_PROBE_SECS, left), 0.1)
        if bg.verify_head:
            chunk = min(HEAD_CHECK_INTERVAL, chunk)
        try:
            return proc.communicate(timeout=chunk)
        except subprocess.TimeoutExpired:
            waited += chunk
            if time.time() >= end or (not bg.verify_head and waited >= budget):
                raise
            if bg.verify_head:
                ok, remote = gitutil.remote_head_matches(bg.pr, bg.sha, gh_cmd=bg.gh_cmd)
                if not ok:
                    raise _HeadChanged(remote)
            description, last_probe = _review_wait_settled(bg.worktree, bg.pr, last_probe)
            if description:
                raise _ReviewWait(description)


def _head_moved(bg: "BackgroundWatch") -> str:
    """Return the new remote sha if verify_head and remote head changed, else ""."""
    if not bg.verify_head:
        return ""
    ok, remote = gitutil.remote_head_matches(bg.pr, bg.sha, gh_cmd=bg.gh_cmd)
    if not ok:
        return remote
    return ""


def real_failures(names: list[str]) -> list[str]:
    """Failed check names minus the by-design ones in IGNORED_CHECKS."""
    return sorted({n for n in names if n not in IGNORED_CHECKS})


def _parse_fail_lines(out: str) -> list[str]:
    """Names in the `fail` column of `gh pr checks` tab-separated output."""
    failed = []
    for line in (out or "").splitlines():
        cols = line.split("\t")
        if len(cols) >= 2 and cols[1].strip() == "fail":
            failed.append(cols[0].strip())
    return failed


def _json_failures(s: str) -> list[str] | None:
    """FAILURE-state names in a recorded `--json` snapshot; None if unparseable."""
    try:
        rows = json.loads(s[s.index("["):s.rindex("]") + 1])
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(rows, list):
        return None
    return [r.get("name", "?") for r in rows
            if isinstance(r, dict) and r.get("state") == "FAILURE"]


@dataclass
class CiOutcome:
    exit_code: int                    # 0 green | 8 failures | -1 indeterminate
    failed: list[str] = field(default_factory=list)
    evidence: str = ""
    head_sha: str = ""
    diverged: bool = False
    stacked_child: object = None   # gitutil.Reconcile when a merged stacked child moved the head; caller restarts review
    error_kind: str = "remote-head-diverged"   # meaningful only when diverged


CI_TERMINAL = ("success", "failure")     # statuses that may be reused at Phase 7


def outcome_path(out_dir: str, sha: str) -> str:
    """Per-head-SHA outcome file. Keyed by SHA so a rebase invalidates it."""
    return os.path.join(out_dir, f"ci-{sha}.json")


def _watch_argv(pr) -> list[str]:
    """The one `gh pr checks --watch` argv used by every watcher in this module."""
    return ["gh", "pr", "checks", str(pr), "--watch", "--interval", str(WATCH_INTERVAL)]


@dataclass
class BackgroundWatch:
    sha: str
    pr: int
    worktree: str
    path: str
    started: float
    lock: threading.Lock = field(default_factory=threading.Lock)
    done: threading.Event = field(default_factory=threading.Event)
    stop: threading.Event = field(default_factory=threading.Event)
    thread: "threading.Thread | None" = None
    proc: "subprocess.Popen | None" = None
    written: bool = False
    status: str = ""
    failed: list[str] = field(default_factory=list)
    evidence: str = ""
    error_kind: str = "remote-head-diverged"   # meaningful only when status == "diverged"
    verify_head: bool = False
    gh_cmd: "list[str] | None" = None
    remote_sha: str = ""


# Background watches started in this process, by PR, oldest first. One post-plan
# run is one process on one PR, so this is that run's watcher list. Every
# --watch launch waits for the live ones ahead of it. Guarded by _LIVE_LOCK.
_LIVE_LOCK = threading.Lock()
_LIVE_WATCHES: "dict[int, list[BackgroundWatch]]" = {}


def _is_live(w: BackgroundWatch) -> bool:
    """No outcome yet, and the thread is running or not started. A thread that
    died before writing an outcome never sets done, so it must not hold others."""
    t = w.thread
    return (not w.done.is_set() and t is not None
            and (t.ident is None or t.is_alive()))


def _register_watch(bg: BackgroundWatch) -> None:
    """Queue bg behind the live watches on its PR. Call after bg.thread is set
    and before it starts, so the thread's own gate finds itself in the list."""
    with _LIVE_LOCK:
        kept = [w for w in _LIVE_WATCHES.get(bg.pr, []) if _is_live(w)]
        kept.append(bg)
        _LIVE_WATCHES[bg.pr] = kept


def _live_watches(pr: int, before: "BackgroundWatch | None" = None) -> "list[BackgroundWatch]":
    """Live watches on pr, oldest first; with `before`, only those queued ahead of
    it. Matches by identity: BackgroundWatch is a dataclass, so == compares fields."""
    with _LIVE_LOCK:
        live = [w for w in _LIVE_WATCHES.get(pr, []) if _is_live(w)]
        if live:
            _LIVE_WATCHES[pr] = live
        else:
            _LIVE_WATCHES.pop(pr, None)
    if before is None:
        return live
    for i, w in enumerate(live):
        if w is before:
            return live[:i]
    return []


def _await_earlier_watches(bg: BackgroundWatch, deadline: float) -> bool:
    """Hold bg's next --watch launch until every watch queued ahead of it on the
    same PR has finished. False when bg was stopped or ran out of time."""
    for other in _live_watches(bg.pr, before=bg):
        while not other.done.wait(1.0):
            if bg.stop.is_set() or time.time() >= deadline:
                return False
            if not _is_live(other):
                break
    return not bg.stop.is_set()


def _await_live_watches(pr: int, deadline: float) -> None:
    """Hold watch_live's own --watch until no background watch on pr is live.

    Waits only and never reads another watch's outcome: the ci-fix re-watches
    call watch_live after checks restarted on the same SHA, where a finished
    outcome is stale. A watch still live when only 60 s of the deadline remain
    is reaped, so the watch launched next is the only one running. With no live
    watch it reads no clock, which keeps tests that script ciwatch.time intact."""
    live = _live_watches(pr)
    if not live:
        return
    end = deadline - 60          # keep the 60 s floor watch_live's own watch always had
    for other in live:
        if not other.done.wait(max(end - time.time(), 0)):
            reap_background_watch(other)


def derive_from_trace(ci: dict | None) -> CiOutcome:
    """Best-effort read of the recorded `gh pr checks` snapshots.

    Fail-closed for arming purposes is irrelevant here (arming already happened
    in 6.5); this only decides SHIPPED terminal reporting, so indeterminate is
    reported as such rather than guessed.
    """
    ci = ci or {}
    snaps = ci.get("snapshots") or []
    tail = ci.get("watch_tail") or ""
    failed: list[str] = []
    saw_failure = False
    for s in [*snaps, tail]:
        if not isinstance(s, str) or not FAIL_STATE.search(s):
            continue
        names = _json_failures(s)
        if names is None:             # unparseable FAILURE text: count it, fail-closed
            saw_failure = True
        elif real_failures(names):
            saw_failure = True
            failed.extend(real_failures(names))
    if saw_failure:
        return CiOutcome(8, sorted(set(failed)), "recorded FAILURE check states")
    if snaps or tail:
        return CiOutcome(0, [], "recorded checks with no code-failing FAILURE states")
    return CiOutcome(-1, [], "no CI watch output recorded in trace")


_KNOWN_BUCKETS = frozenset({"pass", "fail", "pending", "skipping", "cancel"})


@dataclass
class CheckVerdict:
    """Classification of one --json snapshot taken after a non-0/non-8 --watch exit.

    kind: "failure" (exit 8) | "success" (exit 0) | "pending" (wait, no budget burn)
          | "hold" (named indeterminate, stop now) | "retry" (burns one settle try;
          its reason becomes the named hold if the budget runs out).
    """
    kind: str
    reason: str
    failed: list[str] = field(default_factory=list)
    rows: "list[dict] | None" = None


def snapshot_checks(worktree: str, pr: int, timeout: int = 60) -> "list[dict] | None":
    """One `gh pr checks --json name,state,bucket,description` read, normalized.

    [] means gh said no checks are registered ("no checks reported", exit 1).
    None means the snapshot is unavailable: gh missing, timed out, any other
    exit, or output that is not a JSON list of objects. Never raises.
    """
    try:
        proc = subprocess.run(
            ["gh", "pr", "checks", str(pr), "--json", "name,state,bucket,description"],
            cwd=worktree, capture_output=True, text=True, timeout=timeout)
    except (subprocess.TimeoutExpired, OSError):
        return None
    if proc.returncode == 1 and "no checks reported" in (proc.stderr or ""):
        return []
    if proc.returncode not in (0, 8):
        return None
    try:
        rows = json.loads(proc.stdout or "[]")
    except (ValueError, json.JSONDecodeError):
        return None
    if not isinstance(rows, list) or not all(isinstance(r, dict) for r in rows):
        return None
    return [{"name": str(r.get("name") or "?"),
             "state": str(r.get("state") or ""),
             "bucket": str(r.get("bucket") or ""),
             "description": str(r.get("description") or "")} for r in rows]


def _review_wait_description(rows: "list[dict] | None") -> str:
    """The All checks settled description when every other check is done and green and
    that status only waits on /pr-review; "" otherwise, so an unknown is never a wait."""
    if not rows:
        return ""
    found = ""
    for r in rows:
        name, bucket = r.get("name"), r.get("bucket")
        if name == "All checks settled":
            description = str(r.get("description") or "")
            if bucket != "pending" or not description.startswith(REVIEW_PREFIXES):
                return ""
            found = description
        elif name not in IGNORED_CHECKS and bucket not in ("pass", "skipping"):
            return ""
    return found


def review_wait_only(rows: "list[dict] | None") -> bool:
    """True when the checks are green and only the /pr-review wait is pending."""
    return bool(_review_wait_description(rows))


def _review_wait_evidence(description: str) -> str:
    return f"checks green; All checks settled waits on /pr-review: {description}"


def _review_wait_settled(worktree: str, pr: int, last_probe: float) -> "tuple[str, float]":
    """(review-wait description or "", time of the last probe). Reads the checks at
    most once per REVIEW_WAIT_PROBE_SECS, so a watch asks gh no more often than that."""
    now = time.time()
    if now - last_probe < REVIEW_WAIT_PROBE_SECS:
        return "", last_probe
    return _review_wait_description(snapshot_checks(worktree, pr)), now


def bucket_summary(rows: "list[dict] | None") -> str:
    """Compact `bucket=count` line for evidence strings, e.g. "fail=1 pass=6"."""
    if rows is None:
        return "snapshot unavailable"
    if not rows:
        return "no rows"
    counts: dict[str, int] = {}
    for r in rows:
        counts[r["bucket"]] = counts.get(r["bucket"], 0) + 1
    return " ".join(f"{b or '?'}={n}" for b, n in sorted(counts.items()))


def classify_snapshot(rows: "list[dict] | None", watch_stdout: str = "") -> CheckVerdict:
    """Pure verdict for a non-0/non-8 `gh pr checks --watch` exit.

    gh exits 1 (empty stderr) when any check sits in the fail or cancel bucket,
    and 8 only for pending, so exit 1 is where real failures and the by-design
    human-signoff red both land. A pass needs positive evidence: at least one
    non-ignored row, every non-ignored row pass or skipping. Zero rows, rows
    that are all IGNORED_CHECKS, and an unavailable snapshot never pass.
    """
    if rows is None:
        text_fails = real_failures(_parse_fail_lines(watch_stdout))
        if text_fails:                       # red evidence may stand alone; green may not
            return CheckVerdict("failure", "watch output fail rows: "
                                + ", ".join(text_fails), text_fails, None)
        return CheckVerdict("retry", "gh snapshot unavailable", [], None)
    real = [r for r in rows if r["name"] not in IGNORED_CHECKS]
    ignored_red = sorted({r["name"] for r in rows
                          if r["name"] in IGNORED_CHECKS and r["bucket"] == "fail"})
    failed = real_failures([r["name"] for r in real if r["bucket"] == "fail"])
    if failed:
        return CheckVerdict("failure", "fail bucket: " + ", ".join(failed), failed, rows)
    if not real:
        return CheckVerdict("retry", "no checks registered", [], rows)
    unknown = sorted({r["bucket"] or "?" for r in real if r["bucket"] not in _KNOWN_BUCKETS})
    if unknown:
        return CheckVerdict("retry", "gh snapshot unavailable: unrecognized bucket "
                            + ", ".join(unknown), [], rows)
    pending = sorted({r["name"] for r in real if r["bucket"] == "pending"})
    if pending:
        return CheckVerdict("pending", "checks pending: " + ", ".join(pending), [], rows)
    cancelled = sorted({r["name"] for r in real if r["bucket"] == "cancel"})
    if cancelled:
        return CheckVerdict("hold", "checks cancelled: " + ", ".join(cancelled), [], rows)
    if ignored_red:
        return CheckVerdict("success", "only ignored checks failed: "
                            + ", ".join(ignored_red), [], rows)
    return CheckVerdict("success", "every check passed or skipped", [], rows)


def probe_failed_checks(worktree: str, pr: int, timeout: int = 60) -> list[str]:
    """Names of checks on the PR's current head already in gh's `fail` bucket.

    `bucket` is a documented `gh pr checks --json` field with values
    pass|fail|pending|skipping|cancel. Strictly additive and best-effort: any
    failure to run, exit, or parse returns [] so the caller falls through to the
    blocking watch. An empty list means "no failure proven", never "green" — this
    function can only ever ADD a failure verdict, never manufacture a pass.
    IGNORED_CHECKS names are dropped, so a PR whose only red check is
    `human-signoff` falls through to the watch instead of short-circuiting.
    """
    rows = snapshot_checks(worktree, pr, timeout=timeout)
    return real_failures([r["name"] for r in (rows or []) if r["bucket"] == "fail"])


def settled_failures(worktree: str, pr: int, timeout: int = 60) -> list[str]:
    """Fail-bucket names on the PR's head, only when regrace_verdict calls the
    snapshot a settled red. [] while a check that can still change the verdict is
    pending, and on any snapshot failure, so the caller falls through to the
    blocking watch. Like probe_failed_checks it can only add a failure verdict."""
    rows = snapshot_checks(worktree, pr, timeout=timeout)
    if regrace_verdict(rows) != "red":
        return []
    return real_failures([r["name"] for r in rows if r["bucket"] == "fail"])


def _write_outcome(bg: BackgroundWatch, status: str, failed: list[str],
                   evidence: str, probe: list[str] | None = None, *,
                   gh_stdout_tail: str = "",
                   bucket_snapshot: "list[dict] | None" = None) -> None:
    """Write <run_dir>/ci-<sha>.json exactly once. Never raises."""
    with bg.lock:
        if bg.written:
            return
        bg.written = True
        bg.status, bg.failed, bg.evidence = status, sorted(set(failed)), evidence
        payload = {
            "sha": bg.sha, "pr": bg.pr, "status": status,
            "exit_code": {"success": 0, "failure": 8}.get(status, -1),
            "failed_checks": bg.failed,
            "probe": sorted(set(probe or [])),
            "evidence": evidence,
            "gh_stdout_tail": (gh_stdout_tail or "")[-2000:],
            "bucket_snapshot": bucket_snapshot,
            "started": bg.started, "finished": time.time(),
        }
        try:
            tmp = bg.path + ".tmp"
            with open(tmp, "w") as fh:
                json.dump(payload, fh, indent=2, sort_keys=True)
            os.replace(tmp, bg.path)
        except OSError:
            pass          # a missing run dir must never break the harness run
    bg.done.set()


def _watch_thread(bg: BackgroundWatch, timeout: int,
                  settle_tries: int, settle_wait: int) -> None:
    deadline = bg.started + timeout
    last_rc, last_stderr = "none", ""
    last_reason, last_tail, last_rows = "checks never settled", "", None
    tries = 0
    while tries < settle_tries:
        if bg.stop.is_set():
            break
        if not _await_earlier_watches(bg, deadline):
            break
        remaining = deadline - time.time()
        if remaining <= 0:
            break
        launch_error = ""
        with bg.lock:
            if bg.stop.is_set():          # reap already ran and saw no child: launch none
                break
            try:
                # No --fail-fast: human-signoff goes red within seconds on every
                # feat: PR, so fail-fast would stop there and never see real checks.
                proc = subprocess.Popen(
                    _watch_argv(bg.pr),
                    cwd=bg.worktree, stdout=subprocess.PIPE,
                    stderr=subprocess.PIPE, text=True)
                bg.proc = proc
            except OSError as e:
                launch_error = f"gh unavailable: {e}"
        if launch_error:                  # outside bg.lock: _write_outcome takes it
            _write_outcome(bg, "indeterminate", [], launch_error)
            return
        try:
            out, err = _communicate_watching_head(bg, proc, max(remaining, 60))
        except subprocess.TimeoutExpired:
            proc.kill()
            proc.communicate()
            moved = _head_moved(bg)
            if moved:
                bg.remote_sha = moved
                _write_outcome(bg, "head-changed", [],
                               f"timeout after remote head moved {bg.sha[:8]} -> {moved[:8]}")
            else:
                _write_outcome(bg, "timeout", [],
                               f"background gh pr checks --watch exceeded {timeout}s")
            return
        except _ReviewWait as rw:
            proc.terminate()
            try:
                proc.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                proc.kill()
                proc.communicate()
            _write_outcome(bg, "success", [], _review_wait_evidence(rw.description))
            return
        except _HeadChanged as hc:
            proc.kill()
            proc.communicate()
            bg.remote_sha = hc.remote_sha
            _write_outcome(bg, "head-changed", [],
                           f"remote head moved {bg.sha[:8]} -> {hc.remote_sha[:8]} mid-watch")
            return
        if bg.stop.is_set():
            break
        if proc.returncode == 0:
            _write_outcome(bg, "success", [], "gh pr checks --watch exit 0")
            return
        if proc.returncode == 8:
            parsed = _parse_fail_lines(out)
            # The probe runs on EVERY exit 8, including the ignored-only case: a
            # text parse must never be the sole basis for a green verdict, because
            # SKILL.md Phase 7.0 skips the real watch entirely on "success".
            probe = probe_failed_checks(bg.worktree, bg.pr)
            failed = real_failures(parsed) + probe
            if parsed and not failed:
                _write_outcome(bg, "success", [],
                               "gh pr checks --watch exit 8, only ignored checks "
                               "failed: " + ", ".join(sorted(set(parsed))),
                               probe=probe)
                return
            _write_outcome(bg, "failure", failed,
                           "gh pr checks --watch exit 8", probe=probe)
            return
        last_rc, last_stderr = str(proc.returncode), public_cut.cut((err or "").strip(), 200)
        last_tail = (out or "")[-2000:]
        v = classify_snapshot(snapshot_checks(bg.worktree, bg.pr), out or "")
        last_rows = v.rows
        evidence = (f"gh pr checks --watch exit {proc.returncode}: {v.reason} "
                    f"[{bucket_summary(v.rows)}]")
        keep = {"gh_stdout_tail": last_tail, "bucket_snapshot": v.rows}
        if v.kind == "failure":
            _write_outcome(bg, "failure", v.failed, evidence, probe=v.failed, **keep)
            return
        if v.kind == "success":
            _write_outcome(bg, "success", [], evidence, **keep)
            return
        if v.kind == "hold":
            moved = _head_moved(bg)
            if moved:
                bg.remote_sha = moved
                _write_outcome(bg, "head-changed", [],
                               f"{v.reason} after remote head moved "
                               f"{bg.sha[:8]} -> {moved[:8]}", **keep)
            else:
                _write_outcome(bg, "indeterminate", [], evidence, **keep)
            return
        last_reason = v.reason
        if v.kind == "retry":
            tries += 1                  # pending waits without spending the budget
        if tries >= settle_tries:
            break
        if time.time() >= deadline or bg.stop.wait(settle_wait):
            break
    moved = _head_moved(bg)
    if moved:
        bg.remote_sha = moved
        _write_outcome(bg, "head-changed", [],
                       f"timeout after remote head moved {bg.sha[:8]} -> {moved[:8]}")
    else:
        _write_outcome(bg, "timeout", [],
                       f"{last_reason} after {tries} tries; last gh exit {last_rc}: "
                       f"{last_stderr} [{bucket_summary(last_rows)}]",
                       gh_stdout_tail=last_tail, bucket_snapshot=last_rows)


def start_background_watch(worktree: str, pr: int | None, sha: str | None,
                           out_dir: str, timeout: int = 5400,
                           settle_tries: int = 10,
                           settle_wait: int = 30, *,
                           verify_head: bool = False,
                           gh_cmd=None, run_git=None) -> BackgroundWatch | None:
    """Fire-and-forget CI watch for the just-pushed head. Never raises."""
    if not pr or not sha or not out_dir:
        return None                      # clean tree / no PR: nothing to key on
    remote_sha = ""
    if verify_head:
        bg_local = _local_head(worktree, run_git)
        r = gitutil.reconcile_remote_head(pr, sha, bg_local, None, worktree,
                                          gh_cmd=gh_cmd, run_git=run_git)
        if r.action == "diverged":
            bg = BackgroundWatch(sha=sha, pr=int(pr), worktree=worktree,
                                 path=outcome_path(out_dir, sha), started=time.time(),
                                 remote_sha=r.remote_sha, error_kind=r.error_kind)
            _write_outcome(bg, "diverged", [], r.evidence)
            return bg
        if r.action == "synced":
            sha, remote_sha = r.remote_sha, r.remote_sha
    bg = BackgroundWatch(sha=sha, pr=int(pr), worktree=worktree,
                         path=outcome_path(out_dir, sha), started=time.time(),
                         verify_head=verify_head, gh_cmd=gh_cmd, remote_sha=remote_sha)
    bg.thread = threading.Thread(target=_watch_thread,
                                 args=(bg, timeout, settle_tries, settle_wait),
                                 daemon=True, name=f"ciwatch-{sha[:8]}")
    _register_watch(bg)           # before start: the thread's gate looks itself up
    bg.thread.start()
    return bg


def reap_background_watch(bg: BackgroundWatch | None,
                          join_timeout: float = 10.0) -> None:
    """Terminate the child and guarantee an outcome file exists. Never raises."""
    if bg is None:
        return
    try:
        if not bg.done.is_set():
            bg.stop.set()
            with bg.lock:
                proc = bg.proc
            if proc is not None and proc.poll() is None:
                proc.terminate()
                try:
                    proc.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    proc.kill()
        if bg.thread is not None:
            bg.thread.join(timeout=join_timeout)
        _write_outcome(bg, "timeout", [],
                       "background CI watch reaped before CI settled")
    except Exception:                    # teardown must never mask a run's result
        pass


def read_outcome(out_dir: str, sha: str) -> CiOutcome | None:
    """Reusable outcome for this exact head SHA, or None.

    Returns None — never a guess — when the file is missing, unreadable, keyed
    to a different SHA, or carries a non-terminal status. `timeout` and
    `indeterminate` are NOT reusable: they mean "we never learned", and
    reporting them as a Phase 7 verdict would turn an unknown into a claim.
    """
    if not out_dir or not sha:
        return None
    try:
        with open(outcome_path(out_dir, sha)) as fh:
            data = json.load(fh)
    except (OSError, ValueError, json.JSONDecodeError):
        return None
    if not isinstance(data, dict) or data.get("sha") != sha:
        return None
    status = data.get("status")
    if status not in CI_TERMINAL:
        return None
    failed = [str(x) for x in (data.get("failed_checks") or []) if x]
    if status == "failure" and not failed:
        failed = ["(unnamed failing check)"]   # never report exit 8 with an empty list
    return CiOutcome(0 if status == "success" else 8, sorted(set(failed)),
                     f"reused background CI watch for {sha[:8]}: "
                     + (data.get("evidence") or status))


def watch_duration(out_dir: str, sha: str) -> float | None:
    """Seconds the recorded watch for this head ran (finished - started), or None
    when the outcome file is missing, unreadable, keyed to another SHA, or lacks
    numeric timestamps. None means unknown: callers keep today's behavior."""
    if not out_dir or not sha:
        return None
    try:
        with open(outcome_path(out_dir, sha)) as fh:
            data = json.load(fh)
    except (OSError, ValueError):
        return None
    if not isinstance(data, dict) or data.get("sha") != sha:
        return None
    started, finished = data.get("started"), data.get("finished")
    if isinstance(started, bool) or isinstance(finished, bool):
        return None
    if not isinstance(started, (int, float)) or not isinstance(finished, (int, float)):
        return None
    span = float(finished) - float(started)
    return span if span >= 0 else None


def regrace_verdict(rows: "list[dict] | None") -> str:
    """Verdict for a re-probe snapshot. A pending human-signoff or rollup row never
    holds a real red open; with no real red it still reads as pending. Returns
    "pending" (a check queued or running), "red" (a failed or cancelled check and
    nothing pending), "green" (every check passed or skipped), else "unknown" (no
    snapshot, no checks, or a bucket this function does not know)."""
    from harness import cifix  # lazy: cifix pulls in the llm adapter
    if not rows:
        return "unknown"
    skip = IGNORED_CHECKS | cifix.ROLLUP_CHECKS | cifix.STATUS_ROLLUP_CHECKS
    real = [r for r in rows if str(r.get("name") or "") not in skip]
    if any(str(r.get("bucket") or "").lower() == "pending" for r in real):
        return "pending"
    if any(str(r.get("bucket") or "").lower() in ("fail", "cancel") for r in real):
        return "red"
    buckets = [str(r.get("bucket") or "").lower() for r in rows]
    if any(b == "pending" for b in buckets):
        return "pending"
    if any(b in ("fail", "cancel") for b in buckets):
        return "red"
    if all(b in ("pass", "skipping") for b in buckets):
        return "green"
    return "unknown"


def _local_head(worktree: str, run_git=None) -> str:
    """The worktree's real HEAD sha, or "" on any git error. Every reconcile call in
    this module passes it as local_sha, so an unpushed local commit blocks the
    update-branch adopt (backlog#2161). "" makes local_has_nothing_unpushed fail
    closed. The stacked-child gate compares it to sha."""
    _run = run_git or gitutil._default_run_git
    try:
        r = _run(["rev-parse", "HEAD"], worktree)
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return r.stdout.strip() if r.returncode == 0 else ""


def watch_or_reuse(worktree: str, pr: int, sha: str | None, out_dir: str | None,
                   bg: "BackgroundWatch | None" = None, timeout: int = 5400,
                   settle_tries: int = 10, settle_wait: int = 30, *,
                   verify_head: bool = False,
                   gh_cmd=None, run_git=None,
                   allow_stacked_child: bool = False) -> CiOutcome:
    """Phase 7 entry point: reuse the Phase-2 background watch when it applies.

    Ceiling contract: this function's total wall clock is bounded by `timeout`,
    the same ceiling `watch_live` had before. Time spent waiting on the
    background watch is DEDUCTED from the budget handed to the fallback.
    A head that keeps moving is followed up to HEAD_MOVE_RESTART_CAP restarts;
    past that the result is an indeterminate "head moved N times (cap 3)" hold.
    """
    started = time.time()

    if verify_head and sha:
        local_head = _local_head(worktree, run_git)
        r = gitutil.reconcile_remote_head(
            pr, sha, local_head, None, worktree, gh_cmd=gh_cmd, run_git=run_git,
            allow_stacked_child=allow_stacked_child and local_head == sha)
        if r.action == "diverged":
            return CiOutcome(-1, [], r.evidence, head_sha=r.remote_sha, diverged=True,
                             error_kind=r.error_kind)
        if r.action == "stacked-child":  # worktree already reset to the child merge
            return CiOutcome(-1, [], r.evidence, head_sha=r.remote_sha, stacked_child=r)
        if r.action == "synced":
            sha = r.remote_sha      # stale bg no longer matches; falls through to restart

    if sha and out_dir and bg is not None and bg.sha == sha and not bg.done.is_set():
        bg.done.wait(timeout=max(timeout - (time.time() - started), 0))

    got = read_outcome(out_dir or "", sha or "")
    if got is not None:
        return CiOutcome(got.exit_code, got.failed, got.evidence, head_sha=sha or "")

    # Follow a moving head: each head-changed watch is restarted on the synced
    # remote head, up to HEAD_MOVE_RESTART_CAP times. Every restart is a new
    # BackgroundWatch, so it gets a fresh settle clock and settle budget. A
    # timed-out watch keeps the single restart it always had.
    cur_bg, moves, timeout_restarted = bg, 0, False
    while (verify_head and sha and out_dir and cur_bg is not None
           and cur_bg.sha == sha and cur_bg.status in ("head-changed", "timeout")):
        if cur_bg.status == "head-changed":
            moves += 1
            if moves > HEAD_MOVE_RESTART_CAP:
                return CiOutcome(-1, [], f"head moved {moves} times "
                                         f"(cap {HEAD_MOVE_RESTART_CAP})", head_sha=sha)
        elif timeout_restarted:
            break
        else:
            timeout_restarted = True
        restart_local = _local_head(worktree, run_git)
        r2 = gitutil.reconcile_remote_head(
            pr, sha, restart_local, None, worktree, gh_cmd=gh_cmd, run_git=run_git,
            allow_stacked_child=allow_stacked_child and restart_local == sha)
        if r2.action == "diverged":
            return CiOutcome(-1, [], r2.evidence, head_sha=r2.remote_sha, diverged=True,
                             error_kind=r2.error_kind)
        if r2.action == "stacked-child":
            return CiOutcome(-1, [], r2.evidence, head_sha=r2.remote_sha, stacked_child=r2)
        new_sha = r2.remote_sha if r2.remote_sha else sha
        remaining2 = int(timeout - (time.time() - started))
        if cur_bg.status == "head-changed" and remaining2 <= 0:
            return CiOutcome(-1, [], f"head moved {moves} times; CI budget exhausted",
                             head_sha=new_sha)
        bg2 = start_background_watch(worktree, pr, new_sha, out_dir,
                                     timeout=max(remaining2, 60),
                                     verify_head=True, gh_cmd=gh_cmd, run_git=run_git)
        if bg2 is None:
            break
        bg2.done.wait(timeout=max(remaining2, 0))
        reap_background_watch(bg2)
        if bg2.status == "diverged":
            return CiOutcome(-1, [], bg2.evidence, head_sha=bg2.remote_sha, diverged=True,
                             error_kind=bg2.error_kind)
        sha = bg2.sha
        got2 = read_outcome(out_dir, sha)
        if got2 is not None:
            return CiOutcome(got2.exit_code, got2.failed, got2.evidence, head_sha=sha)
        cur_bg = bg2

    remaining = int(timeout - (time.time() - started))
    outcome = watch_live(worktree, pr, timeout=max(remaining, 60),
                         settle_tries=settle_tries, settle_wait=settle_wait)
    return CiOutcome(outcome.exit_code, outcome.failed, outcome.evidence,
                     head_sha=sha or "")


def _keep_red(worktree: str, pr: int, fallback: CiOutcome) -> CiOutcome:
    """A watch that ended with no verdict still reports the red the pre-watch read
    deferred: one probe_failed_checks read, exit 8 when it names a real failure."""
    failed = probe_failed_checks(worktree, pr)
    if failed:
        return CiOutcome(8, failed, "gh pr checks --json: fail bucket on HEAD after "
                                    "an unsettled watch: " + ", ".join(failed))
    return fallback


def _run_watch(worktree: str, pr: int, budget: float):
    """One `gh pr checks --watch` within `budget` seconds, stopped and restarted every
    REVIEW_WAIT_PROBE_SECS to look for a review wait. Raises TimeoutExpired when the
    budget runs out and _ReviewWait when only /pr-review is pending."""
    last_probe, left = time.time(), budget
    while True:
        # A last slice under one gh refresh could never see a result, so it joins this one.
        chunk = left if left - REVIEW_WAIT_PROBE_SECS < WATCH_INTERVAL else REVIEW_WAIT_PROBE_SECS
        try:
            return subprocess.run(_watch_argv(pr), cwd=worktree, capture_output=True,
                                  text=True, timeout=chunk)
        except subprocess.TimeoutExpired:
            left -= chunk
            if left <= 0:
                raise
            description, last_probe = _review_wait_settled(worktree, pr, last_probe)
            if description:
                raise _ReviewWait(description)


def watch_live(worktree: str, pr: int, timeout: int = 5400,
               settle_tries: int = 10, settle_wait: int = 30) -> CiOutcome:
    """Block on `gh pr checks --watch` until CI settles.

    Immediately after pr create, checks may not be reported yet ("no checks
    reported" exit 1) — retry with a short wait. Any other non-0/non-8 exit is
    classified from a --json snapshot (see classify_snapshot); pending checks
    wait without spending the settle budget. Never raises: Phase 7 only decides
    SHIPPED reporting. A background watch still live on the same PR is waited out
    first (see _await_live_watches); its outcome is never reused here.
    """
    deadline = time.time() + timeout
    last_rc = "none"          # str, so the message renders cleanly when the loop never ran
    last_stderr = ""
    last_reason, last_rows = "checks never settled", None
    tries = 0
    while tries < settle_tries:
        already_failed = settled_failures(worktree, pr)
        if already_failed:
            return CiOutcome(8, already_failed,
                             "gh pr checks --json: fail bucket on HEAD: "
                             + ", ".join(already_failed))
        _await_live_watches(pr, deadline)
        try:
            proc = _run_watch(worktree, pr, max(deadline - time.time(), 60))
        except _ReviewWait as rw:
            return CiOutcome(0, [], _review_wait_evidence(rw.description))
        except subprocess.TimeoutExpired:
            # A watch cut off between refreshes misses checks that finished in the
            # last WATCH_INTERVAL: read them once before reporting a timeout.
            exceeded = f"gh pr checks --watch exceeded {timeout}s"
            v = classify_snapshot(snapshot_checks(worktree, pr))
            if v.kind in ("success", "failure"):
                return CiOutcome(0 if v.kind == "success" else 8, v.failed,
                                 f"{exceeded}; final snapshot: {v.reason} "
                                 f"[{bucket_summary(v.rows)}]")
            return _keep_red(worktree, pr, CiOutcome(-1, [], exceeded))
        except OSError as e:
            return CiOutcome(-1, [], f"gh unavailable: {e}")
        if proc.returncode == 0:
            return CiOutcome(0, [], "gh pr checks --watch exit 0")
        if proc.returncode == 8:
            parsed = _parse_fail_lines(proc.stdout)
            failed = real_failures(parsed)
            if parsed and not failed:
                # Corroborate with a fresh --json probe: the pre-watch probe ran
                # before these checks settled, so it cannot stand in for one here.
                probe = probe_failed_checks(worktree, pr)
                if not probe:
                    return CiOutcome(0, [], "gh pr checks --watch exit 8, only ignored "
                                            "checks failed: "
                                            + ", ".join(sorted(set(parsed))))
                failed = probe
            return CiOutcome(8, failed, "gh pr checks --watch exit 8")
        # Non-0/non-8: gh exits 1 when any check is in the fail or cancel bucket
        # (and when no checks are registered yet). Classify a --json snapshot.
        last_rc, last_stderr = str(proc.returncode), public_cut.cut((proc.stderr or "").strip(), 200)
        v = classify_snapshot(snapshot_checks(worktree, pr), proc.stdout or "")
        last_rows = v.rows
        evidence = (f"gh pr checks --watch exit {proc.returncode}: {v.reason} "
                    f"[{bucket_summary(v.rows)}]")
        if v.kind == "failure":
            return CiOutcome(8, v.failed, evidence)
        if v.kind == "success":
            return CiOutcome(0, [], evidence)
        if v.kind == "hold":
            return CiOutcome(-1, [], evidence)
        last_reason = v.reason
        if v.kind == "retry":
            tries += 1                  # pending waits without spending the budget
        if tries >= settle_tries or time.time() >= deadline:
            break
        time.sleep(settle_wait)
    return _keep_red(worktree, pr, CiOutcome(-1, [], f"{last_reason} after {tries} tries; last gh exit "
                                                     f"{last_rc}: {last_stderr} [{bucket_summary(last_rows)}]"))


if __name__ == "__main__":             # one-shot live seam: see plan Phase 1.6
    import argparse
    ap = argparse.ArgumentParser(description="one-shot live CI-watch smoke")
    ap.add_argument("--smoke", action="store_true", required=True)
    ap.add_argument("--worktree", required=True)
    ap.add_argument("--pr", type=int, required=True)
    ap.add_argument("--sha", required=True)
    ap.add_argument("--out-dir", required=True)
    ap.add_argument("--timeout", type=int, default=300)
    a = ap.parse_args()
    _bg = start_background_watch(a.worktree, a.pr, a.sha, a.out_dir,
                                 timeout=a.timeout, settle_tries=3, settle_wait=5)
    if _bg is None:
        raise SystemExit("start_background_watch declined (missing pr/sha/out-dir)")
    _bg.done.wait(a.timeout + 15)
    reap_background_watch(_bg)
    with open(_bg.path) as _fh:
        print(_fh.read())

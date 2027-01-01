"""Git adapter. LiveGit runs real git against a worktree (reads + local commits;
push only to an explicitly provided remote, e.g. a local bare repo in isolated
mode). ReplayGit serves recorded point-in-time state."""
from __future__ import annotations

import os
import re
import subprocess
import sys
import time
from dataclasses import dataclass, field, replace as _dc_replace
from pathlib import Path
from typing import NoReturn, Optional

from .. import netretry, public_cut, usage_pause
from ..mutations import JOURNAL_DIRNAME
from ..state import MUTATION_JOURNAL_PENDING, PRECOMMIT_HANG, SUBPROCESS_TIMEOUT, HarnessError
from ..conflict import classify, parse_unmerged
from ..secret_scan import SCAN_CONFIG_FILES
from .llm import run_bounded

COMMIT_HOOK_TIMEOUT = 300   # seconds for `git commit` incl. bin/pre-commit-hook
GIT_OP_TIMEOUT = 300    # seconds; every other local git call routed through _run/_run_out/_run_bytes
GIT_NET_TIMEOUT = 600   # seconds; fetch, push (runs bin/pre-push-adr-hook), ls-remote, pull
EMERGENCY_GIT_TIMEOUT = 30   # seconds per git call in emergency_abort (SIGTERM cleanup path)
# A hang in any git call fails closed with subprocess-timeout naming `git <subcommand>`.
# Added after the 2026-10-23 run (PR 3352) sat 90 min after "starting commit (pre-commit
# hook)" with no FAILED line: the bounded commit leg was ruled out, which left the then
# unbounded `git add -A` / `git diff --cached` calls at the top of commit_all.
_NET_SUBCOMMANDS = frozenset({"fetch", "push", "ls-remote", "pull"})
# Never take index.lock, so a killed one says nothing about who holds it.
_LOCKLESS_SUBCOMMANDS = frozenset({
    "rev-parse", "rev-list", "show", "log", "merge-base", "merge-tree", "ls-files",
    "cat-file", "for-each-ref", "symbolic-ref", "grep", "ls-tree", "config",
    "update-ref"})  # git-names-ok: a set of subcommand names, not a git call


def _git_timeout(args: tuple[str, ...]) -> int:
    """Read at call time, so tests can monkeypatch either constant."""
    return GIT_NET_TIMEOUT if args and args[0] in _NET_SUBCOMMANDS else GIT_OP_TIMEOUT


def _git_step(args: tuple[str, ...]) -> str:
    """`git <subcommand>`, skipping leading `-c key=val` pairs (e.g. _NO_RERERE)."""
    rest = list(args)
    while len(rest) >= 2 and rest[0] == "-c":
        rest = rest[2:]
    return f"git {rest[0]}" if rest else "git"
FETCH_LOCK_RETRIES = 3      # fetch_base retries after a concurrent-fetch ref-lock race
FETCH_LOCK_BACKOFF = 1.0    # seconds; attempt n sleeps n * this

# bin/lib/branch-base.sh of the checkout this harness runs from (main checkout, ADR-0092).
# The worktree's own copy can predate branch_base_merge_target, so never use it.
BRANCH_BASE_LIB = Path(__file__).resolve().parents[4] / "bin" / "lib" / "branch-base.sh"
MERGE_TARGET_TIMEOUT = 30   # seconds; covers ls-remote (10 s) + gh (5 s) + bash startup
HEAL_TIMEOUT = 75           # seconds; heal: 3 gh calls (5 s each) + paged GraphQL (20 s) + SHA fetch (20 s) + bash startup
_MERGE_TARGET_RE = re.compile(r"origin/[A-Za-z0-9][A-Za-z0-9._/-]*")

# Local gate denials (bin/pre-commit-hook, bin/pre-push-adr-hook) are deterministic:
# re-running the harness hits the identical hook and cannot clear it
# without a human writing an ADR, refreshing a doc, or trimming a rule or skill file. A distinct
# kind lets exit_code_for() emit the fail-closed 3 sentinel, so the run stops for a
# human instead of burning tokens on a guaranteed re-denial.
# Markers are the hooks' own output: bin/pre-push-adr-hook's prefix and its base-check
# line, the guidance lines bin/pre-commit-hook echoes, and
# bin/check-rules-byte-budget's summary line.
_ZERO_SHA = "0" * 40

# EREs passed to `git grep -E` by conflict_marker_sweep. `<<<<<<<` and `>>>>>>>` open
# and close every conflict hunk and must be followed by a space or EOL, so they are
# swept across the whole tree. A bare `=======` is also a Markdown setext heading
# underline, and `|||||||` (the diff3 base marker) can be an ASCII rule, so those two
# are checked only on the paths git reported as conflicted (backlog#1614).
_OPEN_CLOSE_MARKER_RE = r"^(<{7}( |$)|>{7}( |$))"
_SEPARATOR_MARKER_RE = r"^(={7}$|\|{7}( |$))"


def conflict_marker_sweep(run_out, paths):
    """Sweep HEAD for surviving conflict markers and return git grep's (rc, output).

    rc 0 means a marker survives, 1 means clean, and 2 or more means the sweep itself
    failed, which every caller must treat as a failure. Open and close markers are
    searched across the tree; bare separators only in `paths`. Each path is passed as
    a `:(literal)` pathspec so a glob character in a file name matches only that file,
    and a path absent from HEAD (a resolved modify/delete) matches nothing.
    """
    open_rc, open_out = run_out("grep", "-n", "-E", _OPEN_CLOSE_MARKER_RE, "HEAD", "--", ".")
    if open_rc != 1:
        return open_rc, open_out
    scoped_paths = tuple(dict.fromkeys(f":(literal){p}" for p in paths if p))
    if not scoped_paths:
        return 1, open_out
    return run_out("grep", "-n", "-E", _SEPARATOR_MARKER_RE, "HEAD", "--", *scoped_paths)

# bin/pre-push-adr-hook's FIRST arm: the branch does not contain origin/master. It fires
# before the ADR check and shares the hook's prefix, so without its own discriminator it
# reads as an ADR denial -- which is exactly how PR #2314's remediation push was
# misfiled (2026-09-20): master moved during the 35-minute review + fix span, the hook
# said "does not contain origin/master", the harness logged class=adr and gave up.
_STALE_BASE_MARKER = "does not contain origin/master"

# bin/pre-push-adr-hook's plan-row gate (backlog#2441) prints this as its first stderr
# line when a push would turn an applying plan mutation row into NOT-APPLIED. The kind
# never reaches the gatefix seat, which may not edit the plan.
PLAN_ROWS_MARKER = "PLAN-ROWS-NOT-APPLIED:"
PLAN_ROWS_KIND = "plan-rows"


def _raise_if_plan_rows(out: str, cmd: str) -> None:
    """Raise kind plan-rows when a failed push's full output carries the hook marker."""
    if PLAN_ROWS_MARKER in out:
        raise HarnessError(PLAN_ROWS_KIND, f"git push: {cut_output(out, 600)}", cmd=cmd, output=out)


# bin/pre-commit-hook's byte-cap guidance, one per kind of file over its cap. It echoes
# both when both kinds are over.
RULE_OVER_MARKER = "Trim the rule(s) above"
SKILL_OVER_MARKER = "Trim the skill file(s) above"
# Its guidance for the byte gate's other failures. runner.py's _BUDGET_KINDS reads these.
DEAD_GLOB_MARKER = "Fix or remove the dead paths: glob(s) above"
UNCOVERED_FILE_MARKER = "Add each changed file named above"
STUB_POINTER_MARKER = "Restore the stub pointer(s) above"
UNLISTED_RULE_MARKER = "Scope the unlisted rule(s) above"
MISSING_RULE_MARKER = "Restore the allowlisted rule(s) above"

_LOCAL_GATE_MARKERS = (
    "pre-push-adr-hook:",
    "pre-commit-adr-gate:",
    _STALE_BASE_MARKER,
    "One or more checks failed:",
    "Bump last_verified",
    RULE_OVER_MARKER,
    SKILL_OVER_MARKER,
    DEAD_GLOB_MARKER,
    UNCOVERED_FILE_MARKER,
    STUB_POINTER_MARKER,
    UNLISTED_RULE_MARKER,
    MISSING_RULE_MARKER,
)

# Sub-classes of a local-gate denial, in SAFETY order (not frequency order). Only
# "stale-base" and "doc-staleness" are mechanically remediable. "stale-base" sits first
# because its message ALSO carries the ADR hook's prefix, and the ADR arm never runs
# when the base check fails, so the blob cannot mean both. Everything else must
# resolve to the class a human has to clear. Each discriminator is a member of
# _LOCAL_GATE_MARKERS above or the hook's own base-check wording: this reuses the hook
# protocol already declared there and adds no new hook/harness contract.
_GATE_CLASSES = (
    ("stale-base", _STALE_BASE_MARKER),
    ("adr", "pre-push-adr-hook:"),
    ("adr", "pre-commit-adr-gate:"),
    ("byte-budget", RULE_OVER_MARKER),
    ("byte-budget", SKILL_OVER_MARKER),
    ("byte-budget", DEAD_GLOB_MARKER),
    ("byte-budget", UNCOVERED_FILE_MARKER),
    ("byte-budget", STUB_POINTER_MARKER),
    ("byte-budget", UNLISTED_RULE_MARKER),
    ("byte-budget", MISSING_RULE_MARKER),
    ("doc-staleness", "Bump last_verified"),
)


# Every harness rebase runs with rerere off. This repo enables rerere + autoupdate, so a
# recorded resolution can silently stage a conflicted path: the rebase still stops
# (rc != 0) but `ls-files --unmerged` is empty, inventory_conflicts() reports
# "no unmerged paths", and the run dies at exit 3 (preseason-stats-retag, 2026-09-26).
# A replayed resolution is also unreviewed; with rerere off the conflict surfaces as
# real unmerged paths and goes through the resolver + TREE-EQUIVALENT proof instead.
_NO_RERERE = ("-c", "rerere.enabled=false")

_STALE_LEASE_MARKERS = ("stale info", "stale-lease:", "cannot lock ref",
                        "fetch first", "non-fast-forward")

_CLASSIFY_MARKERS = tuple(dict.fromkeys(
    (*_LOCAL_GATE_MARKERS, *(m for _, m in _GATE_CLASSES), *_STALE_LEASE_MARKERS,
     PLAN_ROWS_MARKER)))


def cut_output(text: str | None, limit: int, *, tail: bool = False) -> str:
    """Mask then cut. `keep` lets the denial, stale-base and stale-lease classifiers
    read the result even when the scan cannot run."""
    return public_cut.cut(text, limit, tail=tail, keep=_CLASSIFY_MARKERS)


def is_stale_lease(err: "HarnessError") -> bool:
    """True when a Phase-1 push-failed is a lease/fast-forward rejection a fetch+rebase
    can clear. detached HEAD and lease read failures stay terminal."""
    if err.kind != "push-failed":
        return False
    return any(m in (err.detail or "").lower() for m in _STALE_LEASE_MARKERS)


def is_stale_base(err: "HarnessError") -> bool:
    """True when a local-gate denial is bin/pre-push-adr-hook's base check: HEAD does not
    contain origin/master. A fetch + clean rebase clears it, the same recovery a stale
    lease gets. The hook's ADR arm is a different denial and stays terminal."""
    if err.kind != "local-gate":
        return False
    return _STALE_BASE_MARKER in (err.detail or "")


def classify_local_gate_denial(detail: str) -> str:
    """Sub-classify a HarnessError("local-gate", detail) by which hook denied it.

    Returns "stale-base", "adr", "byte-budget", "doc-staleness", or "unknown".

    "One or more checks failed:" is deliberately NOT a discriminator. It is a generic
    summary line that names no remediable cause, and bin/pre-commit-hook's other
    failure arms ("Fix the above doc issues before committing.", the gofmt arm) carry
    no marker at all -- commit_all() raises "local-gate" on ANY non-zero commit exit,
    so those reach here too and must land in "unknown", which is fail-closed.
    """
    blob = detail or ""
    for name, marker in _GATE_CLASSES:
        if marker in blob:
            return name
    return "unknown"


@dataclass(frozen=True)
class StackedRebaseResult:
    resolved: bool
    reason: str                 # "" on success; why it failed otherwise
    post_resolution_sha: str = ""
    base_sha: str = ""
    manifest_path: str = ""
    notes_path: str = ""
    collapse_warn: str = ""
    auto_resolved: bool = False
    resolved_files: tuple = ()
    squash_note: str = ""
    adapted_lines: tuple = ()


def lostwork_pre_path(key: str) -> str:
    """The pre-rebase PR patch capture_lostwork_pre writes (lostwork.sh reads it too)."""
    return f"/tmp/pr-ready-diff-pre-{key}.patch"


@dataclass(frozen=True)
class ReviewBase:
    """Where the review-facing diff starts. parent is None for the master base and ref is
    then "origin/master". For a stacked PR whose parent is still open, ref is a full commit
    SHA on the parent's side of HEAD, so diff_vs_base(ref) holds only this branch's work."""
    ref: str
    parent: Optional[str] = None

    def describe(self) -> str:
        return "master" if self.parent is None else f"parent {self.parent}@{self.ref[:12]}"


MASTER_REVIEW_BASE = ReviewBase("origin/master")


class LiveGit:
    def __init__(self, worktree: str, push_remote: str | None = None, llm=None,
                 state_dir: str | None = None):
        self.worktree = worktree
        self.state_dir = state_dir or ""  # "" = cost-guard marker dir unavailable
        self.push_remote = push_remote  # None = pushing disabled (typed failure)
        self.llm = llm
        self.last_conflict_resolution: Optional["StackedRebaseResult"] = None
        # Unmerged paths captured at the moment a rebase stopped, BEFORE any abort clears
        # the index. Reset at the start of each rebase method; read by runner.py for the
        # audit log so a fail-closed exit 3 names the files that conflicted.
        self.last_conflict_files: tuple[str, ...] = ()
        # Set by _reconcile_conflict_flag at each rebase start; "" when the marker is absent.
        # The note is for logging only; control flow keys on the FLAG_* state.
        self.last_conflict_flag_note: str = ""
        self.last_conflict_flag_state: str = ""
        # The passing ladder's trail, for the sticky's conflict report only. Kept apart from
        # last_conflict_fix_summary, which the blocked-ship text reads as a failed Sonnet fix.
        self.last_conflict_rung_trail: str = ""
        self.conflict_review_retries: dict[str, int] = {}   # review_resolution retries_out; runner copies into RunResult.retries
        # Probe-only state (set by predict_rebase_conflict, read by resolver_refusal_reason).
        # Stage sets per conflicted path from the merge-tree probe, and whether the probe's
        # net merge is guaranteed to match the per-commit rebase (see predict_rebase_conflict).
        self.last_conflict_stages: dict[str, frozenset[int]] = {}
        self.last_probe_exact: bool = False
        # HEAD before the current rebase; None outside one. The public rebase methods
        # clear it in `finally`. The SIGTERM handler reads it to abort and restore.
        self._pre_rebase_sha: Optional[str] = None
        self.killed_children: list = []    # reap_live_groups()'s return, set by that handler
        self._squashed_from: Optional[str] = None   # pre-squash HEAD while a squash is live
        self._last_squash_note: str = ""
        self._decline_retries_used: int = 0   # Opus decline retries spent this run

    def emergency_abort(self) -> None:
        """Called from the SIGTERM signal handler.

        Aborts any in-progress merge or rebase and hard-resets to the pre-rebase HEAD.
        Acts only when `_pre_rebase_sha` is set AND a rebase directory or MERGE_HEAD is
        present; otherwise it is a no-op to avoid destroying committed work during
        unrelated phases. New untracked files are deleted only after `reset --hard`
        exits 0 and git reports no merge or rebase left; anything else keeps them.
        New files that may survive that cleanup are reported on stderr.

        An index.lock left behind by a git child in `killed_children` is removed first,
        or every restore step below would refuse to run.
        """
        pre = self._pre_rebase_sha
        if pre is None:
            return
        # Only act when git has a stopped rebase (the directory that marks mid-rebase state).
        # --git-path can print a path relative to the worktree, so join it (a no-op
        # when git already printed an absolute one).
        def _git_path(name: str) -> str:
            proc = self._emergency_git("rev-parse", "--git-path", name)
            out = proc.stdout.strip() if proc else ""
            return os.path.join(self.worktree, out) if out else ""
        # A lock older than the child's start belongs to some other process.
        starts = [started for argv, started in self.killed_children
                  if argv[:3] == ["git", "-C", self.worktree]
                  and _git_step(tuple(argv[3:])).split()[-1]
                  not in _NET_SUBCOMMANDS | _LOCKLESS_SUBCOMMANDS]
        if starts:
            try:
                lock = _git_path("index.lock")
                if lock and os.path.getmtime(lock) >= min(starts):
                    os.remove(lock)
            except OSError:  # no lock, or cannot remove it; signal handler: never raise
                pass
        merge_proc = self._emergency_git("rev-parse", "-q", "--verify", "MERGE_HEAD")
        merging = merge_proc.stdout.strip() if merge_proc else ""
        if not merging and not any(
                p and os.path.exists(p)
                for p in (_git_path("rebase-merge"), _git_path("rebase-apply"))):
            if getattr(self, "_squashed_from", None) is not None:
                try:
                    self._restore_pre_squash()
                except Exception:  # signal handler: never raise
                    pass
            return
        # Each step is best-effort: a hang or failure in one must not skip the next.
        results = {
            args[0]: self._emergency_git(*args)
            for args in (("merge", "--abort"), ("rebase", "--abort"),
                         ("reset", "--hard", pre))
        }
        timed_out = [step for step, proc in results.items() if proc is None]
        # A tree still mid-rebase can carry another .gitignore, so a file the branch
        # ignores lists as new and git has no copy of it. A check that cannot answer
        # counts as not restored. rc 1 is the only "MERGE_HEAD is absent" answer.
        reset = results["reset"]
        restored = False
        if reset is not None and reset.returncode == 0:
            head = self._emergency_git("rev-parse", "-q", "--verify", "MERGE_HEAD")
            restored = head is not None and head.returncode == 1 and all(
                p and not os.path.exists(p)
                for p in (_git_path("rebase-merge"), _git_path("rebase-apply")))
        snap = getattr(self, "_untracked0", None)
        leftover = ""  # why new files may still be there after a confirmed restore
        if restored and snap is not None:
            proc = self._emergency_git("ls-files", "--others", "--exclude-standard", "-z")
            if proc is None:
                timed_out.append("ls-files")  # git-names-ok: a step label, not a git call
            if proc is None or proc.returncode != 0:
                leftover = ", but new untracked files could not be listed and may remain"
            else:
                stuck = []
                new = {p for p in (proc.stdout or "").split("\0") if p} - snap
                for rel in sorted(new):
                    try:
                        os.remove(os.path.join(self.worktree, rel))
                    except FileNotFoundError:  # already gone
                        pass
                    except OSError:  # signal handler: never raise
                        stuck.append(rel)
                if stuck:
                    more = f" (+{len(stuck) - 10} more)" if len(stuck) > 10 else ""
                    leftover = (", but new untracked files could not be removed: "
                                f"{', '.join(stuck[:10])}{more}")
        import sys as _sys
        _sys.stderr.write(
            "post-plan harness: SIGTERM — "
            + (f"aborted merge/rebase in {self.worktree}, restored to {pre[:12]}{leftover}"
               if restored else
               f"could not confirm {self.worktree} is restored to {pre[:12]},"
               " untracked files left in place")
            + (f" (timed out or failed to run: {', '.join(timed_out)})" if timed_out else "")
            + "\n"
        )
        _sys.stderr.flush()

    def _emergency_git(self, *args: str):
        """Bounded git call for the SIGTERM cleanup path. Never raises: returns the
        CompletedProcess, or None when git hung (reaped, stale index.lock dropped) or
        could not run. A nonzero rc still returns the process, as the old bare run did."""
        try:
            return run_bounded(["git", "-C", self.worktree, *args], step=_git_step(args),
                               timeout=EMERGENCY_GIT_TIMEOUT, errors="replace")
        except HarnessError as e:
            if e.kind == SUBPROCESS_TIMEOUT:
                try:
                    self._clear_stale_index_lock()
                except Exception:  # signal handler: never raise (e.g. PermissionError)
                    pass
            return None
        except Exception:  # signal handler: never raise (e.g. OSError)
            return None

    def drop_commit(self, pre: str) -> str:
        """Move HEAD back to `pre`, dropping commits made after it.

        Uses `reset --keep` (refuses to clobber unexpected worktree edits) and names the
        reflog action `postplan` so collapse-guard.sh, which treats
        ^(rebase|reset:|filter-branch|amend) reflog subjects as a history rewrite, does
        not read the dropped commit as lost branch work. Returns "" on success and the
        git error text on failure. Never raises: the caller compares `head()` to `pre`
        and fails closed on any mismatch.
        """
        proc = subprocess.run(
            ["git", "-C", self.worktree, "reset", "--keep", pre],
            env={**os.environ, "GIT_REFLOG_ACTION": "postplan"},
            capture_output=True, text=True, errors="replace",
        )
        if proc.returncode != 0:
            return cut_output(proc.stderr.strip() or proc.stdout.strip() or
                              f"reset --keep {pre[:12]} exited {proc.returncode}", 300)
        return ""

    def _bounded(self, args: tuple[str, ...], **kw):
        """run_bounded for a git call. A killed git leaves .git/index.lock behind, which
        would fail emergency_abort and the human re-run, so clear it on a timeout.
        Network ops (fetch, push, ls-remote) never hold the index lock."""
        try:
            return run_bounded(["git", "-C", self.worktree, *args], step=_git_step(args),
                               timeout=_git_timeout(args), **kw)
        except HarnessError as e:
            if e.kind == SUBPROCESS_TIMEOUT and args and args[0] not in ("fetch", "push", "ls-remote"):
                self._clear_stale_index_lock()
            raise

    def _run(self, *args: str, check: bool = True) -> str:
        proc = self._bounded(args, errors="replace")
        if check and proc.returncode != 0:
            # Scan BOTH streams: bin/pre-commit-hook runs its checks with `2>&1` and
            # echoes guidance to stdout, so stderr-only detection misses every
            # commit-path denial. The generic "git" branch keeps its stderr-only
            # shape unchanged.
            blob = f"{proc.stdout}\n{proc.stderr}"
            if any(m in blob for m in _LOCAL_GATE_MARKERS):
                detail = "\n".join(s for s in (proc.stderr.strip(), proc.stdout.strip()) if s)
                raise HarnessError("local-gate", f"git {' '.join(args)}: {cut_output(detail, 600)}",
                                   cmd=f"git {' '.join(args)}", output=detail)
            if netretry.is_remote_unreachable(args, proc.stderr):
                raise HarnessError(netretry.REMOTE_UNREACHABLE_KIND,
                                   f"git {' '.join(args)}: {cut_output(proc.stderr.strip(), 400)}",
                                   cmd=f"git {' '.join(args)}", output=proc.stderr.strip())
            raise HarnessError("git", f"git {' '.join(args)}: {cut_output(proc.stderr.strip(), 400)}",
                               cmd=f"git {' '.join(args)}", output=proc.stderr.strip())
        return proc.stdout

    def _run_out(self, *args: str) -> tuple[int, str]:
        """Raises HarnessError(subprocess-timeout) on a hang. Only a completed git returns an rc."""
        proc = self._bounded(args, errors="replace")
        return proc.returncode, f"{proc.stdout}\n{proc.stderr}".strip()

    def _run_bytes(self, *args: str, check: bool = True) -> bytes:
        """`_run` without text-mode translation. Use only where the bytes are
        written back out verbatim (the lostwork PRE patch): text mode strips
        the CR from CRLF files and replaces non-UTF-8 bytes with U+FFFD, which
        makes lostwork.sh report every CRLF line as LOST (13 blocked runs,
        2026-10-09/10)."""
        proc = self._bounded(args, text=False)
        if check and proc.returncode != 0:
            stdout = proc.stdout.decode("utf-8", errors="replace")
            stderr = proc.stderr.decode("utf-8", errors="replace")
            blob = f"{stdout}\n{stderr}"
            if any(m in blob for m in _LOCAL_GATE_MARKERS):
                detail = "\n".join(s for s in (stderr.strip(), stdout.strip()) if s)
                raise HarnessError("local-gate", f"git {' '.join(args)}: {cut_output(detail, 600)}",
                                   cmd=f"git {' '.join(args)}", output=detail)
            raise HarnessError("git", f"git {' '.join(args)}: {cut_output(stderr.strip(), 400)}",
                               cmd=f"git {' '.join(args)}", output=stderr.strip())
        return proc.stdout

    def _snapshot_conflicted_paths(self) -> tuple[str, ...]:
        """Record the unmerged paths of a stopped rebase on self.last_conflict_files.

        Independent of conflict.inventory_conflicts(): that helper returns files=() when it
        classifies a conflict unresolvable (delete/modify, binary), and this snapshot must
        name the paths in exactly those cases. Never raises: a diagnostic must not mask the
        rebase failure it is describing.
        """
        try:
            out = self._run("diff", "-z", "--name-only", "--diff-filter=U", check=False)
            files = tuple(sorted(p for p in out.split("\0") if p))
        except Exception:
            files = ()
        self.last_conflict_files = files
        return files

    def branch(self) -> str:
        return self._run("rev-parse", "--abbrev-ref", "HEAD").strip()

    def is_dirty(self) -> bool:
        return bool(self._run("status", "--porcelain").strip())

    def _journal_pending(self) -> bool:
        """True when bin/lib/plan-exec-mutations left an unreverted edit (ADR-0199)."""
        git_dir = Path(self._run("rev-parse", "--git-dir").strip())
        if not git_dir.is_absolute():
            git_dir = Path(self.worktree) / git_dir
        return any((git_dir / JOURNAL_DIRNAME).glob("*.meta"))

    def _refuse_if_journal_pending(self) -> None:
        if self._journal_pending():
            raise HarnessError(MUTATION_JOURNAL_PENDING,
                               "exec-mutation journal pending — tree may be mutated; "
                               "refusing to stage/commit")

    def dirty_paths(self) -> list[str]:
        """Every path `git status` reports, one entry per file (untracked dirs expanded).

        `--untracked-files=all` so a new test in a new directory is listed as its file,
        not as `dir/`; `--no-renames` so each record is one path (the conformance fixer
        compares these against exact allowed paths)."""
        out = self._run("status", "--porcelain", "-z", "--untracked-files=all",
                        "--no-renames")
        return [ent[3:] for ent in out.split("\0") if len(ent) > 3]

    def restore_paths(self, paths) -> None:
        """Put `paths` back to HEAD: tracked files are checked out, untracked removed."""
        paths = [p for p in (paths or []) if p]
        if not paths:
            return
        tracked = set(self._run("ls-files", "-z", "--", *paths).split("\0")) - {""}
        if tracked:
            self._run("checkout", "HEAD", "--", *sorted(tracked))
        for p in paths:
            if p not in tracked:
                try:
                    os.remove(os.path.join(self.worktree, p))
                except OSError:
                    pass

    def unstage_paths(self, paths) -> None:
        """Drop `paths` from the index (back to HEAD's entry); the working files stay.

        A commit the pre-commit hook rejected leaves `git add -A` staged; a caller
        that reverts the files must unstage them too or the tree stays dirty."""
        paths = [p for p in (paths or []) if p]
        if paths:
            self._run("reset", "-q", "--", *paths, check=False)

    def strip_head_paths(self, sha: str, paths) -> str:
        """Undo HEAD's change to `paths`; the rest of HEAD's change stays staged.

        HEAD must be `sha`. HEAD moves back to `sha^` with a soft reset, so the commit that
        carried the paths is never pushed. A path that exists in `sha^` gets its `sha^`
        content back in the index and the worktree (modified, deleted, and the old side of
        a rename). A path absent from `sha^` is removed from both (new, and the new side of
        a rename). Returns "" on success and the error text on failure. Never raises: the
        caller verifies the tree and fails closed on anything unclear.
        """
        paths = sorted({p for p in (paths or []) if p})
        if not paths:
            # `ls-tree` with no pathspec lists the whole tree, so an empty call would
            # check every file out of `sha^` and wipe the edits this method must keep.
            return "no paths to strip"
        try:
            if self._run("rev-parse", "HEAD").strip() != self._run("rev-parse", sha).strip():
                return f"HEAD is not {sha[:12]}; refusing to strip"
            base = self._run("rev-parse", f"{sha}^").strip()
            # Named `postplan` for the same reason as drop_commit: collapse-guard.sh reads
            # ^(rebase|reset:|filter-branch|amend) reflog subjects as a history rewrite.
            proc = subprocess.run(
                ["git", "-C", self.worktree, "reset", "--soft", base],
                env={**os.environ, "GIT_REFLOG_ACTION": "postplan"},
                capture_output=True, text=True, errors="replace",
            )
            if proc.returncode != 0:
                return cut_output(proc.stderr.strip() or proc.stdout.strip() or
                                  f"reset --soft {base[:12]} exited {proc.returncode}", 300)
            present = set(self._run("ls-tree", "-r", "-z", "--name-only", base, "--",
                                    *paths).split("\0")) - {""}
            absent = [p for p in paths if p not in present]
            if present:
                self._run("checkout", base, "--", *sorted(present))
            if absent:
                self._run("rm", "-q", "-f", "--ignore-unmatch", "--", *absent)
            if self._run("rev-parse", "HEAD").strip() != base:
                return f"HEAD did not move to {base[:12]}"
            return ""
        except Exception as exc:  # noqa: BLE001 - the caller fails closed on any text
            return str(exc) or exc.__class__.__name__

    def stage_all(self) -> None:
        """post-plan-now fires on a DIRTY worktree by design — stage everything
        so untracked files land in the shippable diff before classification."""
        self._refuse_if_journal_pending()
        self._run("add", "-A")

    def _merge_base(self, base: str) -> str:
        mb = self._run("merge-base", base, "HEAD").strip()
        return mb or base

    def diff_vs_base(self, base: str = "origin/master", target: str | None = None) -> str:
        # merge-base → WORKING TREE: committed + staged + unstaged, and (after
        # stage_all) untracked. `base...HEAD` alone drops the dirty tree, which
        # turns every post-plan-now invocation into a false "nothing to ship".
        # `target` swaps the working-tree endpoint for a commit (the pre-fire
        # review's synthetic commit of the dirty tree, whose only parent is HEAD).
        mb = self._merge_base(base)
        if target is not None:  # diff-target
            return self._run("diff", mb, target)
        return self._run("diff", mb)

    def own_change_diff(self, base: str = "origin/master") -> str:
        # Same range as diff_vs_base, one context line. Feeds the own-change id,
        # which must not move when master edits a line next to a PR hunk.
        return self._run("diff", "-U1", self._merge_base(base))

    def working_diff(self) -> str:
        # staged + unstaged, vs HEAD (what Phase 2 would commit)
        return self._run("diff", "HEAD")

    def has_changes_to_commit(self) -> bool:
        """True when the index differs from HEAD. Call after stage_all(); this is the
        exact question commit_all() asks before it decides to return ""."""
        return bool(self._run("diff", "-z", "--cached", "--name-only").strip())

    def branch_head_subject(self, base: str = "origin/master") -> str:
        """Subject of the newest commit this branch owns, or "" when HEAD is still the
        base's commit. A dirty, never-committed worktree must not borrow master's subject."""
        return self._run("log", "-1", "--format=%s", f"{self._merge_base(base)}..HEAD").strip()

    def changed_files(self, base: str = "origin/master", target: str | None = None) -> list[str]:
        ends = (self._merge_base(base),) if target is None else (self._merge_base(base), target)
        vs_base = self._run("diff", "--name-only", "-z", *ends)
        untracked = self._run("ls-files", "--others", "--exclude-standard", "-z")
        out: list[str] = []
        for chunk in (vs_base, untracked):
            for f in chunk.split("\0"):
                if f and f not in out:
                    out.append(f)
        return out


    def conformance_files(self, base: str = "origin/master") -> list[str]:
        """Every path this branch touched, INCLUDING the old path of a rename.

        `--no-renames` makes git report a rename as a delete of the old path plus an
        add of the new one, so one diff call yields both sides with no extra parsing
        (PR #2514: `R067 .claude/agents/sonnet-4-6.md -> .claude/agents/sonnet-5-5.md`
        held arming condition (3) because only the new path was listed). This is a
        strict superset of `changed_files`, and it is read by the conformance check
        (runner conformance.check / phase_omission_items) and by `fidelity.remediate`'s
        gate-path check; classify() and scope conformance keep reading `changed_files`,
        because an old path showing up there would look like an unplanned file and
        create a new hold. Same two git calls as `changed_files`: no third call.
        """
        vs_base = self._run("diff", "-z", "--no-renames", "--name-only",
                            self._merge_base(base)).strip()
        untracked = self._run("ls-files", "-z", "--others", "--exclude-standard").strip()
        out: list[str] = []
        for chunk in (vs_base, untracked):
            for f in chunk.split("\0"):
                if f and f not in out:
                    out.append(f)
        return out

    def read_worktree_file(self, path: str) -> str | None:
        """Text of `path` in the WORKING TREE, or None when it cannot be read.

        The working tree is what diff_vs_base() diffs against, so this is the text the
        hunks were cut from. Read ONLY by conformance.check's MISSING-METHOD fallback,
        which passes paths from conformance_files(). A path that is absolute, carries
        `..`, or resolves outside the worktree (symlink) is refused with None, as is a
        missing or non-UTF-8 file; the caller treats None as "not declared here".
        """
        if not path or os.path.isabs(path) or ".." in path.split("/"):
            return None
        root = os.path.realpath(self.worktree)
        full = os.path.realpath(os.path.join(root, path))
        if full != root and not full.startswith(root + os.sep):
            return None
        try:
            with open(full, encoding="utf-8") as fh:
                return fh.read()
        except (OSError, UnicodeDecodeError):
            return None

    def modified_files(self, base: str = "origin/master", target: str | None = None) -> list[str]:
        ends = (self._merge_base(base),) if target is None else (self._merge_base(base), target)
        out = self._run("diff", "--diff-filter=M", "--name-only", "-z", *ends)
        return [f for f in out.split("\0") if f]

    def commit_all(self, message: str) -> str:
        self._refuse_if_journal_pending()
        self._run("add", "-A")
        if not self._run("diff", "-z", "--cached", "--name-only").strip():
            return ""
        # A rejected `git commit` is a GATE, not a transient git error. _run's
        # _LOCAL_GATE_MARKERS sniff catches the gates whose wording it enumerates, but
        # bin/pre-commit-hook's gofmt leg ("gofmt: unformatted Go files") and its
        # check-docs leg ("Fix the above doc issues before committing.") match none of
        # them -- those rejections still type "git" and exit 1 on a tree only a human
        # can fix. On the COMMIT path the return
        # code alone is sufficient signal: no blind re-run satisfies a hook
        # that just said no, so there is no message left to enumerate. Kind stays
        # "local-gate" so it lands in runner._FAIL_CLOSED_KINDS and exits 3 -- no new
        # exit code to thread through GATE_CLOSE or the automouse
        # ledger arm, both of which already admit 3. Same direct-subprocess shape as
        # rebase_onto() below; no abort step, because a rejected commit leaves no
        # partial state. BOTH streams are captured: the hook writes its reason to
        # whichever it likes, so rebase_onto's `stderr or stdout` would discard the one
        # line that names the gate.
        try:
            proc = run_bounded(["git", "-C", self.worktree, "commit", "-m", message],
                               step="commit (pre-commit hook)",
                               timeout=COMMIT_HOOK_TIMEOUT, errors="replace")
        except HarnessError as e:
            if e.kind != SUBPROCESS_TIMEOUT:
                raise
            self._clear_stale_index_lock()
            # Distinct kind so the RESULT line and DM say the HOOK hung, not "a subprocess".
            # The add/diff legs above keep subprocess-timeout: their hang is not the hook's.
            raise HarnessError(
                PRECOMMIT_HANG,
                f"pre-commit hook hung past {COMMIT_HOOK_TIMEOUT}s and was killed "
                "(step 'commit (pre-commit hook)')",
                cmd="git commit", output=e.full_output) from None
        if proc.returncode != 0:
            detail = "\n".join(s for s in (proc.stderr.strip(), proc.stdout.strip()) if s)
            raise HarnessError("local-gate",
                               cut_output(detail, 800) or f"git commit exited {proc.returncode}",
                               cmd="git commit", output=detail)
        return self._run("rev-parse", "HEAD").strip()

    def _clear_stale_index_lock(self) -> None:
        """After a reaped commit timeout no git process holds the lock; drop it."""
        try:
            # run_bounded directly: going through self._run would recurse on a timeout.
            rel = run_bounded(["git", "-C", self.worktree, "rev-parse", "--git-path", "index.lock"],
                              step="rev-parse index.lock", timeout=30,
                              errors="replace").stdout.strip()
        except HarnessError:
            return
        if not rel:
            return
        lock = rel if os.path.isabs(rel) else os.path.join(self.worktree, rel)
        try:
            os.remove(lock)
        except FileNotFoundError:
            pass

    def head(self) -> str:
        return self._run("rev-parse", "HEAD").strip()

    def head_tree(self) -> str:
        # a TREE sha, not a commit sha: condition (12) compares trees so a no-op
        # commit (rebase, empty amend) does not invalidate a still-valid review
        return self._run("rev-parse", "HEAD^{tree}").strip()

    def fetch_base(self, base: str = "origin/master") -> None:
        """Freshen the base ref so diff/classification and the later rebase see
        the real remote tip, not a stale local origin/master."""
        remote, _, ref = base.partition("/")
        if not ref:
            return
        # Worktrees share refs/remotes, so two runs fetching at once race on the
        # origin/master ref lock: the loser dies with "cannot lock ref ... is at X but
        # expected Y". The winner already moved the ref, so a retry succeeds. The
        # usage-gate coordinator resumes paused runs in one wave, which hit this
        # (hot-files-base-ref-validate, 2026-10-09).
        # Network blips (ssh kex timeout, connection reset) go through netretry.call:
        # three retries after 5, 20 and 60 s. The lock-race loop keeps its own budget.
        lock_attempt = 0

        def _fetch() -> None:
            nonlocal lock_attempt
            while True:
                try:
                    self._run("fetch", remote, ref)
                    return
                except HarnessError as e:
                    if "cannot lock ref" in (e.detail or "") and lock_attempt < FETCH_LOCK_RETRIES:
                        time.sleep(FETCH_LOCK_BACKOFF * (lock_attempt + 1))
                        lock_attempt += 1
                        continue
                    raise

        netretry.call(_fetch, label=f"git fetch {remote} {ref}")

    def branch_base(self, branch: str | None = None) -> str | None:
        """Stacked-branch parent tip SHA, recorded by bin/wt-new as
        `git config branch.<name>.iblBase`. master is squash/rebase-merged, so once
        the parent merges its SHAs never appear in origin/master and merge-base cannot
        recover this value; the config entry is the only record. Returns None when the
        key is unset (an ordinary non-stacked branch) or when the recorded SHA no
        longer resolves to a commit in this worktree (pruned or rewritten history).
        None is the caller's signal that no auto-resolution is possible."""
        name = branch or self.branch()
        if not name or name == "HEAD":
            return None
        sha = self._run("config", "--get", f"branch.{name}.iblBase",
                        check=False).strip()
        if not sha:
            return None
        # A recorded SHA that no longer resolves would make `rebase --onto` fail with
        # a bad-revision error rather than a conflict, which would surface as a
        # confusing "git" HarnessError. Verify first and degrade to None instead.
        resolved = self._run("rev-parse", "--verify", "--quiet", f"{sha}^{{commit}}",
                             check=False).strip()
        return resolved or None

    def merge_target(self) -> str:
        """The ref Phase 2, rebase-only and the retry refresh merge in: the PR's declared
        base from bin/lib/branch-base.sh branch_base_merge_target (iblBase config, then gh
        baseRefName). "origin/master" for an unstacked branch or a detached HEAD.
        Raises HarnessError("base-resolve") when the branch records an iblBase that no
        layer resolves, when the helper times out, or when it prints anything other
        than one origin/<name> ref. Raises HarnessError("remote-unreachable") when the
        helper returns 2 (a layer could not ask GitHub).
        A stacked branch never silently merges master."""
        name = self.branch()
        if not name or name == "HEAD":
            return "origin/master"
        if not BRANCH_BASE_LIB.is_file():
            raise HarnessError("base-resolve", f"base resolver missing: {BRANCH_BASE_LIB}")
        fix = (f"record the real parent and rerun: "
               f"git config branch.{name}.iblBase <parent-branch>")
        try:
            proc = subprocess.run(
                ["bash", "-c", '. "$1" && branch_base_merge_target "$2" "$3"',
                 "branch-base", str(BRANCH_BASE_LIB), str(self.worktree), name],
                cwd=str(self.worktree), capture_output=True, text=True,
                stdin=subprocess.DEVNULL, timeout=MERGE_TARGET_TIMEOUT)
        except subprocess.TimeoutExpired:
            raise HarnessError("base-resolve",
                               f"base resolution for {name} timed out after "
                               f"{MERGE_TARGET_TIMEOUT}s; {fix}")
        ref = proc.stdout.strip()
        if proc.returncode == 2:   # helper: a layer could not ask GitHub
            raise HarnessError(netretry.REMOTE_UNREACHABLE_KIND,
                               f"could not reach GitHub to resolve the base of {name} "
                               f"(git ls-remote or gh failed); nothing was pushed or "
                               f"opened", output=proc.stderr)
        if proc.returncode != 0 or not _MERGE_TARGET_RE.fullmatch(ref) or ".." in ref:
            raise HarnessError("base-resolve",
                               f"branch {name} is stacked (iblBase set) but its base did "
                               f"not resolve: origin has no such branch and gh gave no "
                               f"answer; {fix}", output=proc.stderr)
        return ref

    def _branch_base_lib(self, fn: str, *args: str, timeout: float = MERGE_TARGET_TIMEOUT) -> tuple[int, str]:
        """Run one bin/lib/branch-base.sh function with this worktree as its first
        argument. Returns (rc, stdout). A missing library is rc 127 and a hang is rc 124,
        so every caller sees a failure."""
        if not BRANCH_BASE_LIB.is_file():
            return 127, ""
        try:
            proc = subprocess.run(
                ["bash", "-c", '. "$1" && shift && "$@"', "branch-base",
                 str(BRANCH_BASE_LIB), fn, str(self.worktree), *args],
                cwd=str(self.worktree), capture_output=True, text=True,
                stdin=subprocess.DEVNULL, timeout=timeout)
        except subprocess.TimeoutExpired:
            return 124, ""
        return proc.returncode, proc.stdout

    def _record_onto(self, onto: str) -> bool:
        """Move the recorded parent boundary (iblBaseTip) to `onto` after a replay.
        Never raises: a failure prints one warning and returns False."""
        try:
            name = self.branch()
            if not name or name == "HEAD":
                return False
            rc, _ = self._branch_base_lib("branch_base_record_onto", name, onto)
        except (HarnessError, OSError, subprocess.SubprocessError) as exc:
            name, rc = "?", f"error: {exc}"
        if rc == 0:
            return True
        print(f"warning: parent tip not recorded for {name} onto {onto} "
              f"(branch_base_record_onto rc={rc})", file=sys.stderr)
        return False

    def _merge_tree_conflicts(self, merge_base: str, base: str,
                              tree: str) -> dict[str, frozenset[int]]:
        """One `git merge-tree --write-tree` probe. Returns {path: stages} for each conflicted
        path; {} means a clean merge. Exit 1 is git's only "conflicts" code, so any other
        non-zero exit raises HarnessError("git") and the caller fails open.

        Without --name-only, stdout is the merged tree OID followed by one
        `mode oid stage<TAB>path` line per conflicted index entry, the exact shape of
        `git ls-files --unmerged`, so conflict.parse_unmerged reads it verbatim. The stage
        sets match what a real rebase leaves (both-modified {1,2,3}, delete/modify two
        stages). Unparseable output raises HarnessError("git"): same fail-open path."""
        proc = subprocess.run(
            ["git", "-C", self.worktree, "merge-tree", "--write-tree",
             "--no-messages", f"--merge-base={merge_base}", base, tree],
            capture_output=True, text=True, errors="replace")
        if proc.returncode == 0:
            return {}
        if proc.returncode != 1:
            raise HarnessError(
                "git", f"git merge-tree (rc={proc.returncode}): {cut_output(proc.stderr.strip(), 400)}")
        # Line 1 is the merged tree OID; skip it.
        body = "\n".join(proc.stdout.splitlines()[1:])
        try:
            parsed = parse_unmerged(body)
        except ValueError as exc:
            raise HarnessError("git", f"git merge-tree: unparseable conflict output: {exc}")
        if not parsed:
            raise HarnessError("git", "git merge-tree exited 1 but listed no conflicted entries")
        return {path: frozenset(stages) for path, stages in parsed.items()}

    def predict_rebase_conflict(self, base: str = "origin/master") -> tuple[str, ...]:
        """Predict, without touching refs, index, or worktree, whether a rebase onto `base`
        will stop on a conflict. Returns the conflicted paths as a sorted tuple, or () if clean.

        Merges the INDEX tree (staged diff), not HEAD. Uses a plain merge-base probe first;
        if that conflicts and branch.<name>.iblBase is set, retries with the iblBase.
        Returns () unless every applicable probe conflicts.

        Raises HarnessError("git") on any git error; the caller treats that as "no prediction"
        and falls through. Does not raise HarnessError("rebase-conflict") — gating on a
        predicted conflict is the caller's responsibility. On a predicted conflict it also
        sets last_conflict_stages and last_probe_exact for resolver_refusal_reason()."""
        self.last_conflict_files = ()
        self.last_conflict_stages = {}
        self.last_probe_exact = False
        tree =self._run("write-tree").strip()
        fork_point = self._run("merge-base", "HEAD", base).strip()
        if not tree or not fork_point:
            raise HarnessError("git", f"conflict probe: empty write-tree/merge-base output "
                                      f"(tree={tree!r}, fork_point={fork_point!r})")
        conflicted = self._merge_tree_conflicts(fork_point, base, tree)
        if not conflicted:
            return ()
        ibl_base = self.branch_base()
        if ibl_base is not None and ibl_base != fork_point:
            onto_conflicted = self._merge_tree_conflicts(ibl_base, base, tree)
            if not onto_conflicted:
                return ()
            conflicted = onto_conflicted
        # Exactness: the probe merges the NET index tree; the rebase replays per commit, and
        # the two can disagree once the branch has >= 1 commit past the fork point. They are
        # identical only when the staged work becomes the single replayed commit. A recorded
        # iblBase gives autoresolve_stacked_rebase a second chance, so the plain-arm verdict
        # is not terminal there either.
        count_out = self._run("rev-list", "--count", f"{fork_point}..HEAD").strip()
        try:
            branch_commits = int(count_out)
        except ValueError:
            raise HarnessError("git", f"conflict probe: bad rev-list --count output {count_out!r}")
        self.last_conflict_files = tuple(sorted(conflicted))
        self.last_conflict_stages = dict(conflicted)
        self.last_probe_exact = branch_commits == 0 and ibl_base is None
        return self.last_conflict_files

    def resolver_refusal_reason(self) -> Optional[str]:
        """Reason the LLM resolver is certain to refuse the conflict the last
        predict_rebase_conflict() call predicted, or None when it might resolve it.

        Decidable before the rebase only through conflict.classify (migration .sql,
        unregistered lockfile, stages != {1, 2, 3}); binary files, LLM decline, marker survival, and the
        lost-work / tree-equivalence proofs are post-LLM and never predicted here. Returns
        None unless the probe was exact (no branch commits past the fork point and no
        iblBase), because only then does the probe's net merge equal the rebase that the
        resolver will see. Paths are checked in sorted order; the first reason wins."""
        if not self.last_probe_exact:
            return None
        for path in sorted(self.last_conflict_stages):
            reason = classify(path, set(self.last_conflict_stages[path]),
                              regen_lockfiles=True)
            if reason is not None:
                return reason
        return None

    def _load_lostwork(self, master_sha: str, key: str) -> Optional[Path]:
        """Load lostwork.sh from a pinned master SHA. Returns the path, or None if absent."""
        lostwork_path = Path(f"/tmp/postplan-lostwork-{key}.sh")
        lostwork_content = self._run(
            "show", f"{master_sha}:.claude/review-shared/scripts/lostwork.sh",
            check=False,
        )
        if not lostwork_content.strip():
            return None
        lostwork_path.write_text(lostwork_content)
        lostwork_path.chmod(0o755)
        return lostwork_path

    def _prove_tree_equivalent(self, lostwork_path: Path, key: str) -> tuple[bool, str]:
        """Run the TREE-EQUIVALENT proof. Gate is conjunctive: stdout AND rc==0.
        A diverged tree exits 0 with TREE DIVERGED — weakening to either operator alone
        would silently admit lost work."""
        rc, proof_out = self._run_lostwork(lostwork_path, key)
        if not ("TREE-EQUIVALENT" in proof_out and rc == 0):
            return False, f"tree proof failed: {cut_output(proof_out.strip(), 400)}"
        return True, proof_out

    def _run_lostwork(self, lostwork_path: Path, key: str) -> tuple[int, str]:
        """Run lostwork.sh and return (rc, untruncated stdout)."""
        proof_proc = subprocess.run(
            ["bash", str(lostwork_path), key],
            capture_output=True, text=True, errors="replace",
            cwd=self.worktree,
        )
        return proof_proc.returncode, proof_proc.stdout

    def _prove_with_adaptations(
        self,
        lostwork_path: Path,
        key: str,
        *,
        resolved_files: tuple,
        adaptations: tuple,
        pre_rebase_sha: str,
        master_sha: str,
    ) -> tuple[bool, str, tuple]:
        """The conjunctive proof, plus one narrow relaxation: a LOST branch-added line
        passes only when it is a deterministic near-match of a rewrite master made in
        the same file, the resolver justified it, and a read-only reviewer CONFIRMED it
        (harness/adaptations.py). A strict pass makes no model call."""
        from ..adaptations import accept_adapted_proof

        rc, out = self._run_lostwork(lostwork_path, key)
        if "TREE-EQUIVALENT" in out and rc == 0:
            return True, out, ()
        merge_base = self._run("merge-base", pre_rebase_sha, master_sha, check=False).strip()
        ok, composed, accepted = accept_adapted_proof(
            self.llm, self._run,
            worktree=self.worktree, key=key, proof_out=out, rc=rc,
            resolved_files=resolved_files, justifications=adaptations,
            merge_base=merge_base, master_sha=master_sha,
        )
        if not ok:
            return (False,
                    f"tree proof failed: {cut_output(out.strip(), 400)} | adaptation rejected: {composed}",
                    ())
        return True, composed, accepted

    def _run_proof(self, lostwork_path: Path, key: str) -> tuple[bool, str]:
        """Strict proof for the conflict ladder. Returns (ok, FULL stdout). Gate is
        conjunctive: stdout contains TREE-EQUIVALENT AND rc==0. A diverged tree exits 0
        with TREE DIVERGED, so weakening to either operator alone admits lost work."""
        rc, proof_out = self._run_lostwork(lostwork_path, key)
        return ("TREE-EQUIVALENT" in proof_out and rc == 0), proof_out

    def _pre_resolve_generated(self, inventory, *, master_sha, pre_rebase_sha):
        """Split flagged generated files out of `inventory`. Returns
        (remaining_inventory, targets). `targets` is () when nothing qualifies, and the
        caller then runs exactly today's path. Never runs the generator; see
        _regen_generated."""
        from .. import conflict_ladder
        targets = conflict_ladder.pre_resolve_targets(
            inventory.files, worktree=self.worktree, stage_sets=inventory.stage_sets)
        if not targets:
            return inventory, ()
        skip = {t.path for t in targets}
        remaining = _dc_replace(
            inventory,
            files=tuple(p for p in inventory.files if p not in skip),
            stage_sets={p: s for p, s in inventory.stage_sets.items() if p not in skip})
        return remaining, targets

    def _regen_generated(self, targets, *, master_sha, pre_rebase_sha):
        """Regenerate `targets` in the in-progress merge and stage the output. Returns the
        exempt paths (targets plus any sibling output the generator changed). Every
        failure calls abort_and_restore, which raises HarnessError."""
        from .. import conflict_ladder
        untracked_before = {p for p in self._run("ls-files", "-z", "--others", "--exclude-standard").split("\0") if p}
        try:
            conflict_ladder.regenerate(
                self._run, self._run_out, worktree=self.worktree,
                master_sha=master_sha, candidates=targets)
        except (RuntimeError, subprocess.TimeoutExpired) as exc:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                              reason=f"resolver declined: {targets[0].path} "
                                     f"(regen failed: {cut_output(str(exc), 300)})")
        # Every auto-merged and LLM-resolved file is staged, so the worktree-vs-index
        # diff holds only generator writes.
        changed = ({p for p in self._run("diff", "-z", "--name-only").split("\0") if p}
                   | ({p for p in self._run("ls-files", "-z", "--others",
                                            "--exclude-standard").split("\0") if p}
                      - untracked_before))
        allowed = conflict_ladder.command_outputs(targets)
        stray = sorted(changed - allowed)
        if stray:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                              reason=f"resolver declined: {targets[0].path} "
                                     f"(regen touched unexpected paths: {', '.join(stray)[:300]})")
        exempt = tuple(sorted({t.path for t in targets} | changed))
        self._run("add", "-A", "--", *exempt)
        return exempt

    def _regen_lockfiles(self, paths, *, master_sha, pre_rebase_sha):
        """Rebuild each set-aside lockfile from master's copy plus the resolved manifest
        and stage it. Returns the paths, which the proof then treats as derived. A failure
        restores the tree with the module's `lockfile: <path> (...)` reason."""
        from .. import lockfile_regen
        done = []
        for path in paths:
            entry = lockfile_regen.regenerable(path)
            try:
                cmd = lockfile_regen.regen_lockfile(
                    entry, run=self._run, worktree=self.worktree, master_sha=master_sha,
                    other_locks=tuple(p for p in paths if p != path))
            except lockfile_regen.LockfileRegenError as exc:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=str(exc))
            self.last_lockfile_regens += ((path, cmd),)
            done.append(path)
        return tuple(done)

    def _rewrite_pre_patch_for_regen(self, key, *, master_sha, pre_rebase_sha, exempt):
        """Rewrite lostwork_pre_path(key) so each exempt path's section is the
        master-to-merged diff of the regenerated file. Every other file's section stays
        byte-identical to the original capture."""
        excludes = [f":(exclude){p}" for p in exempt]
        kept = self._run_bytes("diff", f"{master_sha}...{pre_rebase_sha}", "--", ".", *excludes)
        regen = self._run_bytes("diff", master_sha, "HEAD", "--", *exempt)
        path = Path(lostwork_pre_path(key))
        old = path.read_bytes() if path.exists() else None
        path.write_bytes(kept + regen)

        def undo():
            if old is None:
                path.unlink(missing_ok=True)
            else:
                path.write_bytes(old)
        return undo

    def _run_conflict_ladder(self, *, key, branch, master_sha, pre_rebase_sha,
                             lostwork_path, conflicted, proof_out, regen_exempt=(),
                             stage_sets=None):
        from ..conflict_ladder import LadderContext, default_rungs, run_ladder
        # The sync is a rebase, so the replayed commit has ONE parent (master's tip or the
        # previous replayed commit). Snapshot it now so the parents guard matches that shape.
        head_parents = tuple(self._run("rev-list", "--parents", "-n", "1", "HEAD").split()[1:])
        ctx = LadderContext(
            llm=self.llm, run=self._run, run_out=self._run_out,
            prove=lambda: self._run_proof(lostwork_path, key),
            worktree=self.worktree, key=key, master_sha=master_sha,
            pre_rebase_sha=pre_rebase_sha, conflicted_files=conflicted,
            state_dir=self.state_dir, stage_sets=dict(stage_sets or {}),
            expected_parents=head_parents,
            extend_pre_patch=lambda paths: self._rewrite_pre_patch_for_regen(
                key, master_sha=master_sha, pre_rebase_sha=pre_rebase_sha,
                exempt=tuple(dict.fromkeys([*regen_exempt, *paths]))))
        rungs = default_rungs(branch)
        return run_ladder(ctx, proof_out, rungs=rungs)

    def _run_stacked_lost_retry(self, *, key, master_sha, pre_rebase_sha,
                                lostwork_path, conflicted, proof_out):
        """One Opus rung over the strict proof's LOST list, after an --onto replay. The
        parents are snapshotted now, so a squashed replay (parent = master) and an
        unsquashed one (parent = the previous replayed commit) are both guarded."""
        from ..conflict_ladder import LadderContext, make_opus_rung, run_ladder
        head_parents = tuple(self._run("rev-list", "--parents", "-n", "1", "HEAD").split()[1:])
        ctx = LadderContext(
            llm=self.llm, run=self._run, run_out=self._run_out,
            prove=lambda: self._run_proof(lostwork_path, key),
            worktree=self.worktree, key=key, master_sha=master_sha,
            pre_rebase_sha=pre_rebase_sha, conflicted_files=conflicted,
            state_dir=self.state_dir, extend_pre_patch=None,
            expected_parents=head_parents)
        return run_ladder(ctx, proof_out, rungs=(make_opus_rung(),))

    def _record_resolution(
        self,
        key: str,
        branch: str,
        master_sha: str,
        resolved_files: tuple,
        collapse_warn: str = "",
        proof_out: str = "",
        base_sha: str = "",
        adapted_lines: tuple = (),
        pre_rebase_sha: str = "",
    ) -> tuple[str, str]:
        """Write manifest, notes, condition-(14) flag, and run the conflict reviewer.
        Returns (manifest_path, notes_path)."""
        from .. import conflict_report
        from ..armable import record_conflict_resolution
        from ..conflict import review_resolution, verdict_ok_path

        manifest_names = [p for p in self._run("diff", "-z", "--name-only",
                                               f"{master_sha}...HEAD").split("\0") if p]
        manifest_content = "\n".join(manifest_names) + "\n" if manifest_names else ""
        if not manifest_content.strip():
            raise HarnessError("rebase-conflict",
                               "post-resolution diff is empty; nothing to ship")
        manifest_path = f"/tmp/postplan-conflict-files-{key}.txt"
        Path(manifest_path).write_text(manifest_content)

        if resolved_files:
            autoresolved_path = f"/tmp/postplan-conflict-files-{key}-autoresolved.txt"
            # Union with any list an earlier rebase in this run wrote (stale lists from a
            # previous run are cleared once at run start); de-dup, order preserved.
            prior: list[str] = []
            try:
                prior = [l.strip() for l in
                         Path(autoresolved_path).read_text().splitlines() if l.strip()]
            except OSError:
                pass
            merged = list(dict.fromkeys([*prior, *resolved_files]))
            Path(autoresolved_path).write_text("\n".join(merged) + "\n")

        if resolved_files:
            res_list = ", ".join(resolved_files)
            notes_header = (
                f"Resolution: auto-resolved conflict in {res_list} via per-file "
                f"three-way merge onto `{master_sha}`"
                + (f" from `{base_sha}`" if base_sha else "")
                + ".\n\n"
            )
        else:
            notes_header = (
                f"Resolution: mechanical `--onto` replay onto `{master_sha}`"
                + (f" from `{base_sha}`" if base_sha else "")
                + " with no per-hunk content merge.\n\n"
            )
        file_list = "\n".join(f"- {f}" for f in manifest_content.strip().splitlines())
        notes = (
            f"# Conflict resolution — {branch}\n\n"
            f"{notes_header}"
            f"## Changed files\n\n{file_list}\n\n"
            f"## Proof\n\nTREE-EQUIVALENT\n"
        )
        if adapted_lines:
            notes += "\n## Adapted lines\n\n" + "".join(
                f"- {a.path}: +{a.original} => +{a.adapted} [{a.old} -> {a.new}]\n"
                for a in adapted_lines
            )
        if collapse_warn:
            notes += f"\n## Collapse guard\n\n{collapse_warn}\n"
        notes_path = f"/tmp/postplan-conflict-resolution-{key}.md"
        Path(notes_path).write_text(notes)

        # Write condition-(14) flag only when a model actually touched files.
        # The mechanical --onto replay (resolved_files=()) proves TREE-EQUIVALENT without
        # any model work, so no review is needed and the hold should not fire.
        # The marker records the resolving HEAD so a later run can tell a resolution that
        # is still in history (hold) from one a squash or rebase dropped (stale).
        if resolved_files:
            record_conflict_resolution(branch, self._run("rev-parse", "HEAD").strip())

        if self.llm is not None and resolved_files:
            review_resolution(
                self.llm, self._run,
                worktree=self.worktree, key=key,
                resolved_files=resolved_files, proof_out=proof_out,
                adaptations=adapted_lines,
                retries_out=self.conflict_review_retries,
            )

        if resolved_files:
            # Facts for the sticky's conflict report, beside the marker. Written after the
            # ladder's last rung assignment, so it describes the final amended tree.
            try:
                resolving_sha = self._run("rev-parse", "HEAD").strip()
                conflict_report.write_record(
                    repo=self.worktree,
                    branch=branch,
                    resolving_sha=resolving_sha,
                    resolved_files=list(resolved_files),
                    target_ref=master_sha,
                    review_verdict_path=verdict_ok_path(key, resolving_sha),
                    retries=self.conflict_review_retries.get("conflict-review", 0),
                    # An empty trail means no rung ran in this rebase, so a rung value here
                    # is left over from an earlier attempt.
                    rung=getattr(self, "last_conflict_rung", None) if self.last_conflict_rung_trail else None,
                    fix_summary=self.last_conflict_rung_trail or None,
                    branch_sha=pre_rebase_sha or None,
                )
            except Exception:  # report record never changes the rebase outcome
                pass

        return manifest_path, notes_path

    def _reconcile_conflict_flag(self, branch: str, key: str, base: str) -> None:
        """Drop a condition-(14) marker whose resolution is no longer in HEAD's history.

        Runs at the start of every rebase, before purge_verdict_artifacts, so the marker
        Phase 6.5 reads describes THIS branch history. Fail closed: a git error, an odd
        marker, or a legacy empty marker without rewrite proof keeps the file and the hold.
        """
        import sys as _sys
        from ..armable import (FLAG_ABSENT, FLAG_STALE, FLAG_UNKNOWN,
                               classify_conflict_flag, conflict_flag_path)

        flag = conflict_flag_path(branch)
        notes = f"/tmp/postplan-conflict-resolution-{key}.md"

        def _git(*args: str) -> tuple[int, str]:
            proc = subprocess.run(["git", "-C", self.worktree, *args],
                                  capture_output=True, text=True, errors="replace")
            return proc.returncode, proc.stdout

        class _GitError(Exception):
            pass

        def is_ancestor(sha: str) -> bool:
            rc = _git("merge-base", "--is-ancestor", sha, "HEAD")[0]
            if rc in (0, 1):
                return rc == 0
            # Any other exit is a git error, or the recorded object is gone. cat-file -e
            # exits 1 only for a missing object, so a pruned commit still counts as not an
            # ancestor while a broken repo (128) stays unknown and keeps the hold. No
            # ^{commit} peel: a peel of a missing object exits 128, which would never clear.
            if _git("cat-file", "-e", sha)[0] == 1:
                return False
            raise _GitError(f"git merge-base --is-ancestor exited {rc}")

        def legacy_rewritten(floor: float) -> bool:
            # Two independent witnesses must agree before an empty marker is called stale:
            # (1) no merge commit in base..HEAD -- the harness merge path and the skill both
            #     resolve into a merge commit, and the skill touches its flag BEFORE that
            #     commit exists, so mtime alone would wrongly call it rewritten;
            # (2) every commit in base..HEAD has a committer time strictly newer than the
            #     marker -- squash and rebase re-stamp %ct; the stacked --onto path touches
            #     the marker AFTER its resolution commit, so that commit is never newer.
            # An empty range passes both (nothing on the branch can carry a resolution).
            rc, merges = _git("rev-list", "--merges", "--count", f"{base}..HEAD")
            if rc != 0 or merges.strip() != "0":
                return False
            rc, stamps = _git("log", "--format=%ct", f"{base}..HEAD")
            if rc != 0:
                return False
            try:
                return all(int(s) > floor for s in stamps.split())
            except ValueError:
                return False

        try:
            state, detail = classify_conflict_flag(flag, notes, is_ancestor, legacy_rewritten)
        except (_GitError, OSError) as exc:
            state, detail = FLAG_UNKNOWN, f"git error while classifying: {exc}"
        self.last_conflict_flag_state = state
        if state == FLAG_ABSENT:
            self.last_conflict_flag_note = ""
            return
        if state == FLAG_STALE:
            try:
                os.unlink(flag)
            except OSError as exc:
                note = (f"conflict flag stale but could not be removed: {flag} "
                        f"({exc.__class__.__name__}); hold (14) stays")
            else:
                note = f"conflict flag dropped as stale: {flag} ({detail})"
        elif state == FLAG_UNKNOWN:
            note = f"conflict flag kept (unknown): {flag} ({detail}); hold (14) stays"
        else:
            note = f"conflict flag carried: {flag} ({detail}); hold (14) stays until reviewed"
        self.last_conflict_flag_note = note
        _sys.stderr.write(f"postplan: {note}\n")
        _sys.stderr.flush()

    def _rebind_carried_flag(self, branch: str, pre_rebase_sha: Optional[str] = None) -> None:
        """A clean replay re-stamps the commit a carried condition-(14) marker names.
        Without a new entry the next run finds the old SHA gone and drops the hold with no
        CONFLICT-REVIEW=CLEAN verdict. Append the new HEAD. Only a SHA-bound "carried"
        marker is re-bound; an unknown one stays untouched. A failed write restores the
        pre-rebase head, so the old SHA stays in history and the hold survives."""
        from ..armable import FLAG_CARRIED, conflict_flag_path, record_conflict_resolution
        if self.last_conflict_flag_state != FLAG_CARRIED:
            return
        try:
            try:
                with open(conflict_flag_path(branch), encoding="utf-8") as fh:
                    old_shas = [ln.strip() for ln in fh if ln.strip()]
            except OSError:
                old_shas = []
            new_sha = self._run("rev-parse", "HEAD").strip()
            record_conflict_resolution(branch, new_sha)
            try:  # display-only: the report record follows the marker's new SHA
                from .. import conflict_report
                conflict_report.rebind_records(branch, new_sha, old_shas)
            except Exception:
                pass
        except (OSError, ValueError) as exc:
            if pre_rebase_sha is None:
                raise
            self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                              reason=f"could not re-bind conflict flag: "
                                     f"{exc.__class__.__name__}: {exc}")

    def _rebase_in_progress(self) -> bool:
        for sub in ("rebase-merge", "rebase-apply"):
            p = self._run("rev-parse", "--git-path", sub, check=False).strip()
            if p and os.path.exists(os.path.join(self.worktree, p)):
                return True
        return False

    def _sync_merges_reason(self, master_sha: str) -> str:
        """Non-empty when `master_sha..HEAD` holds a merge commit. A plain rebase (no
        --rebase-merges) linearizes old merges, so this guards a future flag change."""
        merges = self._run("rev-list", "--merges", f"{master_sha}..HEAD").split()
        return "sync left merge commits in master..HEAD" if merges else ""

    def _assert_no_sync_merges(self, master_sha: str, pre_rebase_sha: str) -> None:
        reason = self._sync_merges_reason(master_sha)
        if reason:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=reason)

    def _replay_premerged(self, master_sha: str, pre_rebase_sha: str) -> None:
        """Replay a bin/postplan-fix head onto a master that moved after the fix. The
        head is already one linear commit on the old master, so no squash runs. A
        conflict never enters the ladder, whose review would cover only its own files:
        restore the pre-merged head and fail closed."""
        upstream = self._replay_upstream(master_sha)
        proc = self._bounded(
            (*_NO_RERERE, "rebase", "--onto", master_sha, upstream), errors="replace")
        if proc.returncode == 0:
            self._assert_no_sync_merges(master_sha, pre_rebase_sha)
            return
        if not self._rebase_in_progress():
            raise HarnessError(
                "rebase-conflict",
                f"rebase did not start: {cut_output((proc.stderr or proc.stdout).strip(), 400)}")
        reason = ("premerged head is stale: replaying it onto origin/master conflicted; "
                  "rerun bin/postplan-fix --headless")
        self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=reason)

    def _prove_premerged(self, premerged, master_sha: str, branch: str, key: str,
                         pre_rebase_sha: str) -> None:
        """Prove a pre-merged head, replayed or not, against the pre-fix patch. A replayed
        head that fails the proof is reset to the pre-merged SHA, so the manifest and the
        condition-(14) marker still name a commit in history. A passing replay rebinds
        both to the new HEAD before the conflict review runs."""
        from .. import premerge
        replayed = self._run("rev-parse", "HEAD").strip() != pre_rebase_sha
        out = ""
        lostwork_path = self._load_lostwork(master_sha, key)
        if lostwork_path is None:  # premerged-lostwork-missing
            detail = "tree proof failed: lostwork.sh missing at origin/master"
        else:
            ok, out = self._prove_tree_equivalent(lostwork_path, key)
            detail = "" if ok else out
        if detail:
            if replayed:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=detail)
            raise HarnessError("rebase-conflict", detail)
        if replayed:
            try:
                premerge.record(self.worktree, branch, premerged.pre_sha, premerged.files)
            except premerge.PremergeError as exc:
                # A stacked base puts the replayed parent outside origin/master, which
                # record() refuses. Restore the pre-merged head and fail closed.
                rebind_reason = f"premerged replay could not rebind the manifest: {exc}"
                self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=rebind_reason)
        self._record_resolution(key, branch, master_sha, premerged.files, proof_out=out)

    def _is_ancestor(self, older: str, newer: str) -> bool:
        rc, _ = self._run_out("merge-base", "--is-ancestor", older, newer)
        return rc == 0

    def _parent_landed(self, tip: str) -> bool:
        """True when the parent's changes already sit in origin/master: merged by merge
        commit or fast-forward (tip is an ancestor), or squash-merged (every file the
        parent changed matches origin/master byte for byte). A parent with no changes of
        its own counts as landed: there is nothing to exclude."""
        if self._is_ancestor(tip, "origin/master"):
            return True
        fork = self._run("merge-base", tip, "origin/master").strip()
        paths = [p for p in self._run("diff", "-z", "--name-only", fork, tip).split("\0") if p]
        if not paths:
            return True
        rc, _ = self._run_out("diff", "--quiet", "origin/master", tip, "--", *paths)
        return rc == 0

    def review_base(self) -> ReviewBase:
        """The base for review-facing diffs (Phase 5.5 packet, review cache key,
        unplanned-scope context). Fails closed to MASTER_REVIEW_BASE on an unstacked
        branch, any resolver or git error, a parent ref that is gone, a parent that
        already holds HEAD, a parent that has landed on master, or no candidate newer
        than the master fork point. The review then never covers less than this PR. A
        commit that origin/<parent> dropped merges with this PR, so the base then moves
        down to origin/<parent>, as in copy_base, even while a stale local parent still
        holds the commit. An error in that check also answers master."""
        base = self._stacked_base(for_copy=False)
        if base == MASTER_REVIEW_BASE:
            return base
        try:
            return self._dropped_parent_base(base.ref, base.parent) or base
        except (HarnessError, OSError, subprocess.SubprocessError):
            return MASTER_REVIEW_BASE  # fail closed

    def refresh_copy_parent(self) -> None:
        """Fetch the PR's declared parent before copy_base reads origin/<parent>. Phase 2
        fetches only origin/master, so a parent that another clone force-pushed would
        still look as if it held the commits it dropped. Does nothing on an unstacked
        branch or in a run that may not push. Raises HarnessError when the base does not
        resolve or the fetch fails, for example when the parent branch is gone."""
        if self.push_remote is None:
            return
        target = self.merge_target()
        if target != "origin/master":
            self.fetch_base(target)

    def copy_base(self) -> ReviewBase:
        """The base for the Phase 2 PR writer's diff (backlog#2386): commit message,
        title, summary and body counts. Same resolver as review_base, except that a
        HEAD the parent tip already holds (a dirty stacked worktree with no commit of
        its own) and a parent that landed on master both resolve to merge-base(HEAD,
        parent tip). The writer then describes only this branch's change. When that
        resolver answers master (parent ref gone, PR retargeted to master, GitHub or git
        error), a branch with a recorded parent uses its recorded tip instead
        (backlog#2537). The recorded tip also wins when the resolver's base is its
        ancestor: a parent that amended its last commit moves the merge-base below
        commits that are still the parent's. Neither wins when HEAD holds origin/<parent>
        and the parent dropped the commit: those changes merge with this branch, so the
        base is then origin/<parent> (backlog#2747). Unstacked: the
        resolver's answer. With no usable record, the dropped-commit check still runs on it."""
        rb = self._stacked_base(for_copy=True)
        rec = self._recorded_parent_base()
        base = rec if rb == MASTER_REVIEW_BASE else rb
        if base == MASTER_REVIEW_BASE:
            return base
        try:
            if MASTER_REVIEW_BASE not in (rb, rec):
                if rec.ref != rb.ref and self._is_ancestor(rb.ref, rec.ref):
                    base = rec
            # the recorded parent's name first; a legacy SHA record has none
            parent = next((b.parent for b in (rec, rb) if b != MASTER_REVIEW_BASE
                           and b.parent != "recorded-tip"), "")
            return self._dropped_parent_base(base.ref, parent) or base
        except (HarnessError, OSError, subprocess.SubprocessError):
            return base  # the ownership check failed: keep the answer from before it

    def _dropped_parent_base(self, ref: str, parent: str) -> ReviewBase | None:
        """The PR's own base, origin/<parent>, when the parent no longer has the changes
        up to `ref`, so they merge with this branch (backlog#2747). A HEAD without
        origin/<parent> gets restacked, so the base is then the commit that replay starts
        after. None when that is `ref`: the replay leaves the dropped commits out. An
        earlier run can have moved the start below them, and the replay then carries them
        into the PR. None also when the parent still
        has the changes, on origin or only in the local parent branch because it has not
        pushed them yet. A commit origin once held and lost counts as dropped even while a
        stale local parent still holds it, and even when `ref` is a newer commit that the
        parent never pushed. None too when the PR no longer merges into
        <parent>: a merged and deleted parent leaves a stale origin/<parent> behind. Only
        that last check may ask GitHub, and only for a dropped commit."""
        if not parent:
            return None
        remote = f"refs/remotes/origin/{parent}"
        tip = self._run("rev-parse", "--verify", "--quiet", f"{remote}^{{commit}}",
                        check=False).strip()
        origin_tip = tip
        if tip and not self._is_ancestor(tip, "HEAD") and not self._holds_changes(tip, ref):
            start = self._replay_start(tip)
            if start and start != ref and self._is_ancestor(start, ref):
                tip = start  # the restack replays start..ref along with this branch
        if not tip or not self._is_ancestor(tip, "HEAD") or self._holds_changes(tip, ref):
            return None
        if not self._was_published(remote, ref):
            local = self._run("rev-parse", "--verify", "--quiet",
                              f"refs/heads/{parent}^{{commit}}", check=False).strip()
            if local and self._holds_changes(local, ref):
                if not self._dropped_below(remote, origin_tip, tip, ref):
                    return None  # the parent has not pushed it yet
        if self.merge_target() != f"origin/{parent}":
            return None  # the PR was retargeted: the restack replays only its own commits
        # Measured from the parent's tip. A HEAD that merged a newer master forks from it
        # above `tip`, even when the parent still has commits of its own below this branch.
        master_mb = self._run("merge-base", tip, "origin/master").strip()
        if tip == master_mb or not self._is_ancestor(master_mb, tip):
            return MASTER_REVIEW_BASE  # nothing of the parent is left below this branch
        return ReviewBase(tip, parent)

    def _replay_start(self, target: str) -> str:
        """The commit a restack onto `target` replays from, or "" when none is recorded.
        Read-only: _replay_upstream can also switch a merged parent to master."""
        rc, out = self._branch_base_lib("branch_base_replay_upstream", self.branch(), target)
        return out.strip() if rc == 0 else ""

    def _dropped_below(self, remote: str, origin_tip: str, start: str, ref: str) -> bool:
        """True when the parent dropped a commit below an unpushed `ref`. Looks at the newest
        commit in `start..ref` that origin once held. A parent that amended or rebased that
        commit still has its changes."""
        below = self._run("rev-list", "--topo-order", ref, f"^{start}", f"^{origin_tip}",
                          "^origin/master").split()[1:]
        pushed = next((c for c in below if self._was_published(remote, c)), "")
        return bool(pushed) and not self._holds_changes(origin_tip, pushed)

    def _holds_changes(self, tip: str, ref: str) -> bool:
        """True when `tip` changed every file that `ref` changed since the two forked. A tip
        that contains `ref` forks at `ref` itself, which leaves no file to look for."""
        fork = self._run("merge-base", ref, tip).strip()
        mine, theirs = (
            set(filter(None, self._run("diff", "-z", "--no-renames", "--name-only",
                                       fork, c).split("\0"))) for c in (ref, tip))
        if self._rolled_back(fork, ref, tip):
            return False
        return mine <= theirs

    def _rolled_back(self, fork: str, ref: str, tip: str) -> bool:
        """True when a file in `tip` is as it was partway through `fork..ref`, so `tip`
        dropped a later edit of a file it still changes. A parent that drops a commit and
        commits a new edit of the same file looks like an amend, and this misses it."""
        def entries(*cmd: str) -> list[tuple[str, str, str]]:
            out = self._run(*cmd, "--raw", "-z", "--no-abbrev", "--no-renames")
            return re.findall(r":\d+ \d+ ([0-9a-f]+) ([0-9a-f]+) [A-Z]\0([^\0]+)", out)
        # equal blobs are a mode-only change: the parent still has the content
        now = {(path, new) for old, new, path in entries("diff", ref, tip) if old != new}
        return bool(now & {(path, new) for _, new, path in
                           entries("log", "--format=", f"{fork}..{ref}")})

    def _was_published(self, remote: str, ref: str) -> bool:
        """True when the reflog of the tracking ref shows that origin once held `ref`."""
        seen = self._run("log", "-g", "--format=%H", remote, "--", check=False).split()
        if not seen:
            return False
        # @{N} on an N-entry reflog is the value before its oldest entry
        oldest = self._run("rev-parse", "--verify", "--quiet",
                           f"{remote}@{{{len(seen)}}}", check=False).strip()
        return any(self._is_ancestor(ref, c) for c in dict.fromkeys([*seen, oldest]) if c)

    def _recorded_parent_base(self) -> ReviewBase:
        """copy_base's view from the record: the parent tip bin/wt-new recorded (iblBaseTip, read by
        branch_base_tip_get). Offline. Used only when HEAD holds the tip and the tip is
        strictly newer than the master fork point; once master has been merged in, the
        tip no longer bounds this branch's work. Anything else is MASTER_REVIEW_BASE.
        Never used for review_base: the review must not cover less than the PR."""
        try:
            name = self.branch()
            if not name or name == "HEAD":
                return MASTER_REVIEW_BASE
            parent = self._run("config", "--get", f"branch.{name}.iblBase",
                               check=False).strip()
            if parent in ("", "master"):
                return MASTER_REVIEW_BASE  # unstacked, even with a stale iblBaseTip
            rc, out = self._branch_base_lib("branch_base_tip_get", name)
            recorded = out.strip()
            if rc != 0 or not recorded:
                return MASTER_REVIEW_BASE  # no valid record
            if not self._is_ancestor(recorded, "HEAD"):
                return MASTER_REVIEW_BASE  # record is not in this branch
            master_mb = self._run("merge-base", "HEAD", "origin/master").strip()
            if recorded == master_mb or not self._is_ancestor(master_mb, recorded):
                return MASTER_REVIEW_BASE  # nothing newer than master
            # a legacy iblBase holds a SHA, which can be older than iblBaseTip: no name to show
            nameless = re.fullmatch(r"[0-9a-f]{40}", parent)
            return ReviewBase(recorded, "recorded-tip" if nameless else parent)
        except (HarnessError, OSError, subprocess.SubprocessError):
            return MASTER_REVIEW_BASE  # fail closed

    def _stacked_base(self, *, for_copy: bool) -> ReviewBase:
        """The base for review-facing diffs (Phase 5.5 packet, review cache key,
        unplanned-scope context). Fails closed to MASTER_REVIEW_BASE on an unstacked
        branch, any resolver or git error, a parent ref that is gone, a parent that
        already holds HEAD, a parent that has landed on master, or no candidate newer
        than the master fork point. The review then never covers less than this PR."""
        try:
            target = self.merge_target()
            if target == "origin/master":
                return MASTER_REVIEW_BASE  # unstacked
            tip = self._run("rev-parse", "--verify", "--quiet", f"{target}^{{commit}}",
                            check=False).strip()
            if not tip:
                return MASTER_REVIEW_BASE  # parent ref gone
            if not for_copy and self._is_ancestor("HEAD", tip):
                return MASTER_REVIEW_BASE  # parent already holds HEAD
            if not for_copy and self._parent_landed(tip):
                return MASTER_REVIEW_BASE  # parent landed on master
            master_mb = self._run("merge-base", "HEAD", "origin/master").strip()
            best = master_mb
            for cand in (self._run("merge-base", "HEAD", tip).strip(), self.branch_base()):
                if cand and self._is_ancestor(cand, "HEAD") and self._is_ancestor(best, cand):
                    best = cand
            if best == master_mb:
                return MASTER_REVIEW_BASE  # nothing newer than master
            return ReviewBase(best, target[len("origin/"):])
        except (HarnessError, OSError, subprocess.SubprocessError):
            return MASTER_REVIEW_BASE  # fail closed

    def _replay_upstream(self, target_sha: str) -> str:
        """The commit a `rebase --onto <target_sha>` replay starts after.

        The rule lives in bin/lib/branch-base.sh (branch_base_replay_upstream): an
        unstacked branch replays from the merge-base, a stacked one from its recorded
        parent tip. A stacked branch with no provable tip raises base-resolve, unless
        branch_base_heal_merged_parent proves its parent merged and switches it to master."""
        name = self.branch()
        if not name or name == "HEAD":
            return self._run("merge-base", "HEAD", target_sha).strip()
        rc, out = self._branch_base_lib("branch_base_replay_upstream", name, target_sha)
        if rc == 3:
            # Stacked with no recorded tip. A merged parent heals to master only on proof
            # (bin/lib/branch-base.sh branch_base_heal_merged_parent, ADR-0330).
            hrc, line = self._branch_base_lib(
                "branch_base_heal_merged_parent", name, target_sha,
                timeout=HEAL_TIMEOUT)
            if hrc == 0 and line.strip():
                print(line.strip(), file=sys.stderr, flush=True)
                rc, out = self._branch_base_lib("branch_base_replay_upstream", name, target_sha)
        if rc == 0 and out.strip():
            return out.strip()
        raise HarnessError("base-resolve", f"{name}: no provable parent tip for the replay "
                           f"(branch_base_replay_upstream rc={rc}); record it with "
                           "bin/burndown-loop unblock-base-done")

    def rebase_onto(self, base: str = "origin/master") -> None:
        # Every exit (return or raise) disarms the SIGTERM restore point. A failed run
        # also undoes a squash this run made, so a retry never starts from the squashed head.
        ok = False
        self._replay_target_sha = None
        branch, untracked0 = self.branch(), self._untracked()
        self._untracked0 = untracked0  # rebase_onto: arm abort cleanup
        try:
            self._rebase_onto(base)
            ok = True
        except usage_pause.UsagePause as p:
            raise self._undo_paused_rebase(p, branch, untracked0) from None
        finally:
            if not ok:
                self._restore_pre_squash()
            self._squashed_from = None
            self._pre_rebase_sha = None
            self._untracked0 = None  # rebase_onto: disarm abort cleanup
        self._record_onto(self._replay_target_sha or base)

    def _rebase_live(self) -> bool:
        """True while git has a stopped rebase or merge in this worktree."""
        for sub in ("rebase-merge", "rebase-apply"):
            p = self._run("rev-parse", "--git-path", sub, check=False).strip()
            if p and os.path.exists(os.path.join(self.worktree, p)):
                return True
        return bool(self._run("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).strip())

    def _untracked(self) -> frozenset:
        out = self._run("ls-files", "--others", "--exclude-standard", "-z")  # strict: a failed listing raises
        return frozenset(p for p in out.split("\0") if p)

    def _abort_restore(self, *, pre_rebase_sha: str, reason: str) -> NoReturn:
        """Every LiveGit abort goes through here, so abort_and_restore receives the
        untracked snapshot the public entry point took and removes resolver-made files
        (backlog#2357). Outside an entry point the snapshot is None and nothing is removed."""
        from ..conflict import abort_and_restore
        abort_and_restore(self._run, worktree=self.worktree,
                          pre_rebase_sha=pre_rebase_sha, reason=reason,
                          untracked_before=getattr(self, "_untracked0", None))

    def _restore_after_refusal(self, refusal: HarnessError, pre_rebase_sha: str) -> NoReturn:
        """A refusal escaping resolve_all leaves the rebase stopped. Restore the branch,
        then keep the refusal's kind so the run exits 1. A failed restore raises instead."""
        try:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=refusal.detail)
        except HarnessError as restored:
            if "RESTORE-FAILED" in restored.detail:
                raise
        raise refusal

    def _undo_paused_rebase(self, p: "usage_pause.UsagePause", branch: str,
                            untracked0: frozenset) -> BaseException:
        """Undo a rebase a usage pause stopped mid-way. Returns the exception to raise.

        UsagePause is a BaseException, so no `except` in the rebase path runs
        abort_and_restore on a pause. Left alone, the worktree stays mid-rebase on a
        detached HEAD and `bin/post-plan-now --resume-paused` refuses it on every retry
        (2026-12-07, plan-now-always-queue). The resumed run starts the rebase over, so
        the half-done one is dropped here: abort, reset to the pre-rebase tip, verify.
        A verified restore returns a clean pause (exit 75). A failed one returns
        RESTORE-FAILED (exit 3). No rebase live: the pause goes up unchanged.
        """
        pre = self._pre_rebase_sha
        if pre is None or not self._rebase_live():
            return p
        self._run("merge", "--abort", check=False)
        self._run("rebase", "--abort", check=False)
        rc, out = self._run_out("reset", "--hard", pre)
        problems = []
        if rc != 0:
            problems.append(f"reset --hard {pre[:12]} failed: {cut_output(out, 200)}")
        if self._rebase_live():
            problems.append("rebase or merge still live")
        head = self._run("rev-parse", "HEAD", check=False).strip()
        if head != pre:
            problems.append(f"HEAD={head[:12]} not {pre[:12]}")
        cur_branch = self._run("rev-parse", "--abbrev-ref", "HEAD", check=False).strip()
        if cur_branch != branch:
            problems.append(f"on {cur_branch!r}, not {branch!r}")
        tracked = self._run("status", "--porcelain", "--untracked-files=no", check=False).strip()
        if tracked:
            problems.append(f"tracked changes: {tracked[:200]}")
        # A resumed run stages with `git add -A`, so a file the resolver created would ship.
        new_files = sorted(self._untracked() - untracked0)
        if new_files:
            problems.append(f"new untracked files: {', '.join(new_files[:5])}")
        if problems:
            return HarnessError(
                "rebase-conflict",
                f"RESTORE-FAILED after usage pause ({p.purpose}): {'; '.join(problems)}")
        sys.stderr.write(f"post-plan harness: usage pause mid-rebase; aborted it and "
                         f"restored {branch} to {pre[:12]}\n")
        # A dirty edit in another cwd (not this worktree) still needs its own record.
        if p.dirty and p.cwd and os.path.realpath(p.cwd) != os.path.realpath(self.worktree):
            return p
        return usage_pause.UsagePause(p.purpose)

    def _rebase_onto(self, base: str) -> None:
        """Repo pre-push policy (bin/pre-push-adr-hook) requires origin/master to be an
        ancestor of HEAD. This replays the branch's own commits onto `base` with
        `git rebase --onto`, so the branch stays linear. A conflicting replay aborts,
        squashes the branch's own range to one commit, and retries, so every conflict
        surfaces at one stop. Conflict → attempt auto-resolution; if that fails or is
        not applicable, abort the rebase, restore the tree, and raise
        HarnessError. Fail closed: exit_code_for() maps this to exit 3, which
        bin/post-plan-now stops there for a human."""
        from ..conflict import (
            DECLINE_RETRY_MODEL, MAX_DECLINE_RETRIES, SYNC_BRANCH_STAGE,
            assert_text_only, inventory_conflicts,
            purge_verdict_artifacts, resolve_all, restore_prior_verdict,
        )
        from ..conflict_ladder import RUNG_REGEN, ladder_failure_reason

        from .. import premerge

        branch = self.branch()
        key = branch.replace("/", "-")
        self.last_conflict_files = ()
        self.last_conflict_resolution = None
        self.last_conflict_rung = ""
        self.last_conflict_fix_summary = ""
        self.last_conflict_rung_trail = ""
        self.last_lockfile_regens: tuple[tuple[str, str], ...] = ()
        self.conflict_review_retries = {}
        master_sha = self._run("rev-parse", base).strip()
        self._replay_target_sha = master_sha

        pre_rebase_sha = self._run("rev-parse", "HEAD").strip()
        self._pre_rebase_sha = pre_rebase_sha  # arm SIGTERM handler
        # A SHA-bound manifest from bin/postplan-fix --headless marks HEAD as a merge the
        # bot already committed. It applies only to that exact HEAD; any later commit
        # drops it (the condition-(14) flag still holds the PR).
        premerged = premerge.load(key)
        if premerged is not None and premerged.sha != pre_rebase_sha:
            premerged = None
        pre_ref = premerged.pre_sha if premerged is not None else "HEAD"
        pre_patch = self._run_bytes("diff", f"{master_sha}...{pre_ref}")
        if pre_patch.strip():
            Path(lostwork_pre_path(key)).write_bytes(pre_patch)

        self._reconcile_conflict_flag(branch, key, base)
        purge_verdict_artifacts(key, keep_sha=pre_rebase_sha)

        contained_rc, _ = self._run_out("merge-base", "--is-ancestor", master_sha, "HEAD")
        if premerged is not None:
            # A head that still carries a merge commit (a manifest from the old
            # merge-based script) fails closed, behind master or not. A replay would
            # drop the merge and any edit made inside it.
            merges = self._run("rev-list", "--merges", f"{master_sha}..HEAD").strip()
            if merges:  # premerged-merge-guard
                raise HarnessError(
                    "rebase-conflict",
                    "premerged head carries a merge commit; "
                    "rerun bin/postplan-fix --headless")
            if contained_rc != 0:
                self._replay_premerged(master_sha, pre_rebase_sha)
            self._prove_premerged(premerged, master_sha, branch, key, pre_rebase_sha)
            return
        if contained_rc == 0:
            restore_prior_verdict(key, self._run("rev-parse", "HEAD").strip())
            return

        upstream = self._replay_upstream(master_sha)
        # A per-commit replay drops merge commits, and any edit made inside one with them.
        # Collapse a merge-carrying range first: the squash keeps the tree identical.
        replay_start = pre_rebase_sha
        self._squashed_from = pre_rebase_sha  # armed BEFORE the ref moves
        pre_squashed, pre_squash_note, pre_squash_fatal = self._squash_merge_range_for_replay(
            upstream, branch, pre_rebase_sha)
        if pre_squashed:
            self._last_squash_note = pre_squash_note
            replay_start = pre_squashed
        else:
            self._squashed_from = None
        if pre_squash_fatal:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=pre_squash_note)
        proc = self._bounded(
            (*_NO_RERERE, "rebase", "--onto", master_sha, upstream), errors="replace")
        if proc.returncode != 0 and not self._rebase_in_progress():
            # git refused before replaying (dirty tree, bad ref): nothing to abort.
            raise HarnessError(
                "rebase-conflict",
                f"rebase did not start: {cut_output((proc.stderr or proc.stdout).strip(), 400)}")
        if proc.returncode == 0:
            self._assert_no_sync_merges(master_sha, pre_rebase_sha)
            self._rebind_carried_flag(branch, pre_rebase_sha)
            return
        conflict_detail = cut_output((proc.stderr or proc.stdout).strip(), 400)

        if self.llm is None or not pre_patch.strip():
            # No LLM or no pre-patch: immediate abort-and-restore. Snapshot the
            # unmerged set FIRST; the abort clears it.
            files = self._snapshot_conflicted_paths()
            self._bounded(("rebase", "--abort"), errors="replace")
            raise HarnessError(
                "rebase-conflict",
                f"{conflict_detail} | conflicted: {', '.join(files) or '?'}",
            )

        # Replay the branch's own range squashed, so the resolver sees one stop.
        abort_proc = self._bounded(("rebase", "--abort"), errors="replace")
        if (abort_proc.returncode != 0
                or self._run("rev-parse", "HEAD").strip() != replay_start):
            self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                              reason=f"rebase --abort before squash failed: "
                                     f"{cut_output((abort_proc.stderr or abort_proc.stdout).strip(), 300)}")
        self._squashed_from = pre_rebase_sha  # armed BEFORE the ref moves
        squashed_head, squash_note, squash_fatal = self._squash_merge_range_for_replay(
            upstream, branch, replay_start, include_linear=True)
        self._last_squash_note = squash_note
        if not squashed_head and replay_start == pre_rebase_sha:
            self._squashed_from = None
        if squash_fatal:
            self._abort_restore(pre_rebase_sha=pre_rebase_sha, reason=squash_note)
        proc = self._bounded(
            (*_NO_RERERE, "rebase", "--onto", master_sha, upstream), errors="replace")
        if proc.returncode == 0:
            self._assert_no_sync_merges(master_sha, pre_rebase_sha)
            self._rebind_carried_flag(branch, pre_rebase_sha)
            return
        if not self._rebase_in_progress():
            self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                              reason=f"rebase did not start: "
                                     f"{cut_output((proc.stderr or proc.stdout).strip(), 400)}")

        if proc.returncode != 0:
            try:
                self._snapshot_conflicted_paths()
                inventory = inventory_conflicts(self._run, regen_lockfiles=True)
                if inventory.unresolvable_reason:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=inventory.unresolvable_reason)

                llm_inventory, regen_targets = self._pre_resolve_generated(
                    inventory, master_sha=master_sha, pre_rebase_sha=pre_rebase_sha)
                resolve_result = resolve_all(self.llm, self._run, worktree=self.worktree,
                                            key=key, inventory=llm_inventory,
                                            branch_stage=SYNC_BRANCH_STAGE, master_sha=master_sha,
                                            pre_sha=pre_rebase_sha,
                                            decline_retry_model=DECLINE_RETRY_MODEL,
                                            max_decline_retries=MAX_DECLINE_RETRIES - self._decline_retries_used)
                self._decline_retries_used += resolve_result.decline_retries
                if not resolve_result.success:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=resolve_result.reason)

                regen_exempt = ()
                if regen_targets:
                    regen_exempt = self._regen_generated(
                        regen_targets, master_sha=master_sha, pre_rebase_sha=pre_rebase_sha)
                if inventory.lockfiles:
                    regen_exempt = tuple(sorted({*regen_exempt, *self._regen_lockfiles(
                        inventory.lockfiles, master_sha=master_sha,
                        pre_rebase_sha=pre_rebase_sha)}))

                # `rebase --continue` commits the staged resolution through the
                # sequencer, which skips pre-commit (like `git commit -n`). Run the hook
                # explicitly; a denial restores the tree with the hook's own text.
                hook_proc = run_bounded(
                    ["git", "-C", self.worktree, "hook", "run", "--ignore-missing", "pre-commit"],
                    step="git hook run pre-commit", timeout=COMMIT_HOOK_TIMEOUT,
                    errors="replace")
                if hook_proc.returncode != 0:
                    hook_out = "\n".join(s for s in (hook_proc.stderr.strip(), hook_proc.stdout.strip()) if s)
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"pre-commit hook denied the resolution: {cut_output(hook_out, 400)}")
                env = {**os.environ, "GIT_EDITOR": "true"}
                cont_proc = self._bounded((*_NO_RERERE, "rebase", "--continue"),
                                          errors="replace", env=env)
                if cont_proc.returncode != 0:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"rebase --continue failed: {cut_output((cont_proc.stderr or cont_proc.stdout).strip(), 400)}")
                merge_reason = self._sync_merges_reason(master_sha)
                if merge_reason:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=merge_reason)

                # Marker sweep (conflict_marker_sweep): open/close markers across the
                # tree, bare separators on the conflicted paths only. git grep exits 0 on
                # a match, 1 on no match, and >=2 on its own failure, so branch on rc.
                sweep_rc, sweep_out = conflict_marker_sweep(self._run_out, [*inventory.files, *inventory.lockfiles])
                if sweep_rc == 0:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"conflict markers survive after resolution: {cut_output(sweep_out.strip(), 200)}")
                if sweep_rc != 1:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"marker sweep failed rc={sweep_rc}: {cut_output(sweep_out.strip(), 200)}")

                # A copy-only target was taken from master byte-for-byte, never
                # three-way merged, so the text guard does not apply to it. Every
                # LLM-resolved and generator-regenerated path is still checked.
                binary_exempt = {t.path for t in regen_targets if t.command is None}
                text_reason = assert_text_only(
                    self.worktree,
                    [*(p for p in inventory.files if p not in binary_exempt),
                     *inventory.lockfiles])
                if text_reason:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=text_reason)

                if regen_exempt:
                    self._rewrite_pre_patch_for_regen(
                        key, master_sha=master_sha, pre_rebase_sha=pre_rebase_sha,
                        exempt=regen_exempt)
                lostwork_path = self._load_lostwork(master_sha, key)
                if lostwork_path is None:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason="lostwork.sh not found at pinned master SHA")

                proof_ok, proof_out, adapted = self._prove_with_adaptations(
                    lostwork_path, key,
                    resolved_files=resolve_result.resolved_files,
                    adaptations=resolve_result.adaptations,
                    pre_rebase_sha=pre_rebase_sha, master_sha=master_sha,
                )
                resolved_files = tuple(sorted(set(resolve_result.resolved_files) | set(regen_exempt)))
                self.last_conflict_rung = "first-pass"
                if regen_exempt and not llm_inventory.files:
                    self.last_conflict_rung = RUNG_REGEN
                if not proof_ok:
                    # The ladder needs the full LOST list; proof_out is the 400-char
                    # reason string when the adaptation path rejected. Re-run the strict proof.
                    _strict_ok, first_proof = self._run_proof(lostwork_path, key)
                    adapt_trail = tuple(
                        f"adaptation rejected: {p}" for p in proof_out.split(" | adaptation rejected: ", 1)[1:])
                    try:
                        outcome = self._run_conflict_ladder(
                            key=key, branch=branch, master_sha=master_sha,
                            pre_rebase_sha=pre_rebase_sha, lostwork_path=lostwork_path,
                            conflicted=tuple(inventory.files), proof_out=first_proof,
                            regen_exempt=regen_exempt, stage_sets=inventory.stage_sets)
                    except HarnessError as exc:
                        # The outer `except HarnessError: raise` does not restore, so a
                        # HarnessError escaping the ladder restores here.
                        self.last_conflict_rung = "exhausted"
                        self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                          reason=ladder_failure_reason(
                                              first_proof,
                                              adapt_trail + (f"ladder error: {exc.kind}: {exc.detail}",)))
                    if outcome.refusal:
                        self.last_conflict_rung = "exhausted"
                        raise outcome.refusal  # the outer handler restores and keeps the kind
                    if not outcome.rung:
                        self.last_conflict_rung = "exhausted"
                        # Only entries from a run where the guard reached the proof:
                        # the DM line says the proof still failed.
                        self.last_conflict_fix_summary = next(
                            (t for t in outcome.trail
                             if t == "sonnet-fix: proof still failed"
                             or t.startswith("sonnet-fix: partial (")), "")
                        self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                          reason=ladder_failure_reason(first_proof, adapt_trail + tuple(outcome.trail)))
                    self.last_conflict_rung = outcome.rung
                    self.last_conflict_rung_trail = "; ".join(outcome.trail)
                    proof_out = outcome.proof_out
                    resolved_files = outcome.resolved_files
                    adapted = ()  # a ladder rung re-proved strictly; no adaptation relaxation applies

                try:
                    manifest_path, notes_path = self._record_resolution(
                        key, branch, master_sha, resolved_files,
                        proof_out=proof_out, adapted_lines=adapted,
                        pre_rebase_sha=pre_rebase_sha,
                    )
                except HarnessError as exc:
                    # Phase 3c: a HarnessError from _record_resolution (empty post-resolution
                    # diff) must restore too — the outer `except HarnessError: raise` exists
                    # only so abort_and_restore's own raise is not re-restored.
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=exc.detail)

                self.last_conflict_resolution = StackedRebaseResult(
                    resolved=True, reason="",
                    post_resolution_sha=self.head(),
                    base_sha=master_sha,
                    manifest_path=manifest_path,
                    notes_path=notes_path,
                    auto_resolved=True,
                    adapted_lines=adapted,
                    resolved_files=resolved_files,
                )
            except HarnessError as exc:
                if exc.kind == "llm-refusal":
                    self._restore_after_refusal(exc, pre_rebase_sha)
                raise
            except Exception as exc:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=f"unexpected error during auto-resolve: {exc}")

    def _squash_merge_range_for_replay(
        self, ibl_base: str, branch: str, pre_sha: str, *, include_linear: bool = False,
    ) -> tuple[str, str, bool]:
        """Collapse a merge-carrying `ibl_base..HEAD` range into one tree-identical commit.

        Returns (new_head, note, fatal). A per-commit --onto replay drops merge commits and
        the conflict resolutions they recorded, so a branch commit that an earlier merge
        already reconciled conflicts again. The squash replays the branch's net change
        instead. A linear range is rewritten only when the caller passes
        `include_linear=True`, which the stacked path does after an unsquashed replay
        conflicts; a one-commit range is never rewritten.
        """
        merges = self._run("rev-list", "--merges", "--count", f"{ibl_base}..{pre_sha}").strip()
        linear = merges in ("", "0")
        if linear and not include_linear:
            return "", "", False
        mb = self._run("merge-base", ibl_base, pre_sha, check=False).strip()
        if not mb:
            return "", "squash skipped: no merge-base between iblBase and HEAD", False
        count = self._run("rev-list", "--count", f"{mb}..{pre_sha}").strip()
        if linear and int(count or "0") < 2:
            return "", "", False
        # The squash keeps only the first commit's subject. The push scan reads the subject to
        # tell an agent's change to its config from a person's, so that commit must stay.
        if self._run("rev-list", "--full-history", f"{mb}..{pre_sha}", "--not", "--remotes",
                     "--", *SCAN_CONFIG_FILES).strip():
            return "", "squash skipped: an unpushed commit changes the secret-scan config", False
        tree = self._run("rev-parse", f"{pre_sha}^{{tree}}").strip()

        # --first-parent keeps a master commit that arrived via a merge out of the pick.
        src = self._run("rev-list", "--first-parent", "--no-merges", "--reverse",
                        f"{mb}..{pre_sha}").split()
        if src:
            msg = self._run("log", "-1", "--format=%B", src[0])
            name, email, date = self._run(
                "log", "-1", "--format=%an%x00%ae%x00%ad", "--date=raw", src[0],
            ).rstrip("\n").split("\x00")
            env = {**os.environ, "GIT_AUTHOR_NAME": name, "GIT_AUTHOR_EMAIL": email,
                   "GIT_AUTHOR_DATE": date}
        else:
            msg = "chore: squash branch history before replay\n"
            env = dict(os.environ)

        # commit-tree runs no hooks and touches neither the index nor the worktree.
        proc = subprocess.run(
            ["git", "-C", self.worktree, "-c", "commit.gpgsign=false", "commit-tree",
             tree, "-p", mb, "-F", "-"],
            input=msg, env=env, capture_output=True, text=True, errors="replace",
        )
        if proc.returncode != 0:
            return "", f"squash skipped: commit-tree failed: {cut_output(proc.stderr.strip(), 200)}", False
        new = proc.stdout.strip()

        # Net-diff identity guard: the squash must not change what the PR ships. Checked
        # before update-ref, so a mismatch moves no ref and needs no restore.
        new_tree = self._run("rev-parse", f"{new}^{{tree}}").strip()
        new_parent = self._run("rev-parse", f"{new}^").strip()
        pre_diff = self._run_bytes("diff", "--binary", ibl_base, pre_sha)
        new_diff = self._run_bytes("diff", "--binary", ibl_base, new)
        if new_tree != tree or new_parent != mb or pre_diff != new_diff:
            return "", (f"squash aborted: net diff vs {ibl_base[:12]} changed "
                        f"({pre_sha[:12]} -> {new[:12]})"), True

        # The reflog message starts with `postplan:` so collapse-guard.sh, which treats
        # ^(rebase|reset:|filter-branch|amend) entries as rewrites, does not match it.
        rc, out = self._run_out(
            "update-ref", "-m",
            f"postplan: squash {count} commits ({merges} merges) before --onto replay",
            f"refs/heads/{branch}", new, pre_sha,
        )
        if rc != 0:
            return "", f"squash aborted: update-ref compare-and-swap failed: {cut_output(out.strip(), 200)}", True
        return new, f"squashed {count} commits ({merges} merges) {pre_sha[:12]} -> {new[:12]} onto {mb[:12]}", False

    def _restore_pre_squash(self) -> None:
        pre = self._squashed_from
        if pre is None:
            return
        # A live rebase/merge is abort_and_restore's state to own; never move a ref under it.
        for sub in ("rebase-merge", "rebase-apply"):
            p = self._run("rev-parse", "--git-path", sub, check=False).strip()
            if p and os.path.exists(os.path.join(self.worktree, p)):
                return
        if self._run("rev-parse", "-q", "--verify", "MERGE_HEAD", check=False).strip():
            return
        cur = self._run("rev-parse", "HEAD").strip()
        if cur == pre:
            return
        branch = self._run("rev-parse", "--abbrev-ref", "HEAD").strip()
        if branch == "HEAD":
            return  # detached: not a branch tip this run moved
        # Identical trees need no worktree write and no `reset:` reflog entry (collapse-guard
        # reads that as a rewrite); differing trees use --keep, which refuses to clobber edits.
        same_tree = (self._run("rev-parse", f"{cur}^{{tree}}").strip()
                     == self._run("rev-parse", f"{pre}^{{tree}}").strip())
        rc, out = (self._run_out("update-ref", "-m", "postplan: restore pre-squash HEAD",
                                 f"refs/heads/{branch}", pre, cur)
                   if same_tree else self._run_out("reset", "--keep", pre))
        if rc != 0:
            raise HarnessError("rebase-conflict",
                               f"RESTORE-FAILED: pre-squash HEAD {pre[:12]} not restored: {cut_output(out.strip(), 300)}")

    def autoresolve_stacked_rebase(self) -> "StackedRebaseResult":
        resolved = False
        self._replay_target_sha = None
        branch, untracked0 = self.branch(), self._untracked()
        self._untracked0 = untracked0  # stacked: arm abort cleanup
        try:
            result = self._autoresolve_stacked_rebase()
            resolved = result.resolved
            if resolved:
                self._record_onto(self._replay_target_sha)
            return _dc_replace(result, squash_note=self._last_squash_note)
        except usage_pause.UsagePause as p:
            raise self._undo_paused_rebase(p, branch, untracked0) from None
        finally:
            if not resolved:
                self._restore_pre_squash()
            self._squashed_from = None
            self._pre_rebase_sha = None
            self._untracked0 = None  # stacked: disarm abort cleanup

    def _autoresolve_stacked_rebase(self) -> "StackedRebaseResult":
        """Resolve a squash-trap stacked-branch conflict via `git rebase --onto`.
        Returns a StackedRebaseResult; never raises on a decline — the caller owns
        the single decision about exit 3."""
        branch = self.branch()
        key = branch.replace("/", "-")
        self.last_conflict_files = ()
        self.last_conflict_rung_trail = ""
        self._squashed_from = None
        self._last_squash_note = ""

        # Step 2: iblBase (early return before any network/expensive call)
        ibl_base = self.branch_base()
        if ibl_base is None:
            return StackedRebaseResult(False, "no branch.<name>.iblBase recorded; not a known stacked branch")

        # Step 3: refuse dirty tree
        if self.is_dirty():
            return StackedRebaseResult(False, "worktree dirty at resolution entry")

        # Pin master_sha once, BEFORE the pre-side capture, so the proof's base and the
        # rebase target come from the same fetch (a concurrent fetch cannot split them).
        master_sha = self._run("rev-parse", "origin/master").strip()
        self._replay_target_sha = master_sha

        # Step 4: pre-side capture — must happen before touching history.
        # The replay boundary comes from _replay_upstream (the shared tip rule). When that
        # boundary is already on the pinned master_sha, `{master_sha}...HEAD` starts at
        # merge-base(master_sha, HEAD) and holds only the branch's net change (same range
        # as the plain path in _rebase_onto); a stale local `master` ref would otherwise
        # carry master's own commits into the proof. A parent tip that master lacks keeps
        # the tip range, so the parent's unmerged work is not charged to this branch.
        # No provable tip declines here, before any history change.
        try:
            tip_upstream = self._replay_upstream(master_sha)
        except HarnessError:
            return StackedRebaseResult(False, "no provable parent tip; record it with bin/burndown-loop unblock-base-done")
        on_master, _ = self._run_out("merge-base", "--is-ancestor", tip_upstream, master_sha)
        pre_base = master_sha if on_master == 0 else tip_upstream
        pre_patch = self._run_bytes("diff", f"{pre_base}...HEAD")
        if not pre_patch.strip():
            return StackedRebaseResult(False, "pre-rebase diff vs iblBase is empty")
        Path(lostwork_pre_path(key)).write_bytes(pre_patch)

        # Step 5: extract proof and guard scripts by pinned git show
        lostwork_path = self._load_lostwork(master_sha, key)
        if lostwork_path is None:
            return StackedRebaseResult(False, "lostwork.sh not found at pinned master SHA")

        collapse_guard_path = Path(f"/tmp/postplan-collapse-guard-{key}.sh")
        collapse_content = self._run(
            "show", f"{master_sha}:.claude/review-shared/scripts/collapse-guard.sh",
            check=False,
        )
        if not collapse_content.strip():
            return StackedRebaseResult(False, "collapse-guard.sh not found at pinned master SHA")
        collapse_guard_path.write_text(collapse_content)
        collapse_guard_path.chmod(0o755)

        # Step 6: collapse guard — check then record
        collapse_warn = ""
        check_proc = subprocess.run(
            ["bash", str(collapse_guard_path), "check", key, branch],
            capture_output=True, text=True, errors="replace",
            cwd=self.worktree,
        )
        check_out = check_proc.stdout + check_proc.stderr
        if "STOP: PRIOR-COLLAPSE-DETECTED" in check_out or check_proc.returncode != 0:
            return StackedRebaseResult(False, f"collapse guard check failed: {cut_output(check_out, 400)}")
        for line in check_out.splitlines():
            if "COLLAPSE-GUARD: WARN" in line:
                collapse_warn = line.strip()
                break

        record_proc = subprocess.run(
            ["bash", str(collapse_guard_path), "record", key, branch],
            capture_output=True, text=True, errors="replace",
            cwd=self.worktree,
        )
        if record_proc.returncode != 0:
            return StackedRebaseResult(
                False,
                f"collapse guard record failed: {cut_output((record_proc.stderr or record_proc.stdout).strip(), 400)}",
            )

        # Step 7: the --onto rebase (bounded via _bounded, same shape as rebase_onto)
        from ..conflict import (
            DECLINE_RETRY_MODEL, MAX_DECLINE_RETRIES, SYNC_BRANCH_STAGE,
            assert_text_only, inventory_conflicts,
            purge_verdict_artifacts, resolve_all,
        )

        pre_rebase_sha = self._run("rev-parse", "HEAD").strip()
        self._pre_rebase_sha = pre_rebase_sha  # arm SIGTERM handler
        self._reconcile_conflict_flag(branch, key, pre_base)
        purge_verdict_artifacts(key)

        # Step 6.5: collapse a merge-carrying range into one tree-identical commit, so the
        # --onto replay sees the branch's net change, not commits whose conflicts a dropped
        # merge already resolved. Runs AFTER collapse-guard `record` (records the true
        # pre-squash tip) and AFTER pre_rebase_sha is armed (restore point = pre-squash HEAD).
        self._squashed_from = pre_rebase_sha  # armed BEFORE the ref moves; restore is a no-op while HEAD == pre
        squashed_head, squash_note, squash_fatal = self._squash_merge_range_for_replay(
            pre_base, branch, pre_rebase_sha,
        )
        self._last_squash_note = squash_note
        if not squashed_head:
            self._squashed_from = None
        if squash_fatal:
            return StackedRebaseResult(False, squash_note)

        rebase_proc = self._bounded(
            (*_NO_RERERE, "rebase", "--onto", master_sha, pre_base, branch),
            errors="replace")
        # Step 7.5: a linear multi-commit range whose replay conflicts is squashed and
        # replayed once, so the resolver sees one stop against the branch's final content.
        if (rebase_proc.returncode != 0 and not squashed_head and self.llm is not None
                and int(self._run("rev-list", "--count",
                                  f"{pre_base}..{pre_rebase_sha}").strip() or "0") >= 2):
            abort_proc = self._bounded(("rebase", "--abort"), errors="replace")
            if (abort_proc.returncode != 0
                    or self._run("rev-parse", "HEAD").strip() != pre_rebase_sha):
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=f"rebase --abort before linear squash failed: "
                                         f"{cut_output((abort_proc.stderr or abort_proc.stdout).strip(), 300)}")
            self._squashed_from = pre_rebase_sha  # armed BEFORE the ref moves
            squashed_head, squash_note, squash_fatal = self._squash_merge_range_for_replay(
                pre_base, branch, pre_rebase_sha, include_linear=True,
            )
            self._last_squash_note = squash_note
            if not squashed_head:
                self._squashed_from = None
            if squash_fatal:
                return StackedRebaseResult(False, squash_note)
            rebase_proc = self._bounded(
                (*_NO_RERERE, "rebase", "--onto", master_sha, pre_base, branch),
                errors="replace")
        auto_resolved_files: tuple = ()
        adaptations: tuple = ()
        if rebase_proc.returncode != 0:
            if self.llm is None:
                # No LLM: immediate decline. Snapshot the unmerged set FIRST; the abort
                # clears it.
                files = self._snapshot_conflicted_paths()
                self._bounded(("rebase", "--abort"), errors="replace")
                return StackedRebaseResult(
                    False,
                    f"--onto rebase still conflicts: {cut_output((rebase_proc.stderr or rebase_proc.stdout).strip(), 400)}"
                    f" | conflicted: {', '.join(files) or '?'}",
                )

            try:
                self._snapshot_conflicted_paths()
                # regen_lockfiles stays off: this path has no derived-file pre-patch rewrite (extend_pre_patch=None).
                inventory = inventory_conflicts(self._run)
                if inventory.unresolvable_reason:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=inventory.unresolvable_reason)

                resolve_result = resolve_all(self.llm, self._run, worktree=self.worktree,
                                            key=key, inventory=inventory,
                                            branch_stage=SYNC_BRANCH_STAGE, master_sha=master_sha,
                                            pre_sha=pre_rebase_sha,
                                            replay_base=pre_base if pre_base != master_sha else "",
                                            decline_retry_model=DECLINE_RETRY_MODEL,
                                            max_decline_retries=MAX_DECLINE_RETRIES - self._decline_retries_used)
                self._decline_retries_used += resolve_result.decline_retries
                if not resolve_result.success:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=resolve_result.reason)

                env = {**os.environ, "GIT_EDITOR": "true"}
                cont_proc = self._bounded((*_NO_RERERE, "rebase", "--continue"),
                                          errors="replace", env=env)
                if cont_proc.returncode != 0:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"rebase --continue failed: {cut_output((cont_proc.stderr or cont_proc.stdout).strip(), 400)}")

                # Marker sweep (conflict_marker_sweep): open/close markers across the
                # tree, bare separators on the conflicted paths only. git grep exits 0 on
                # a match, 1 on no match, and >=2 on its own failure, so branch on rc.
                sweep_rc, sweep_out = conflict_marker_sweep(self._run_out, inventory.files)
                if sweep_rc == 0:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"conflict markers survive after resolution: {cut_output(sweep_out.strip(), 200)}")
                if sweep_rc != 1:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=f"marker sweep failed rc={sweep_rc}: {cut_output(sweep_out.strip(), 200)}")

                text_reason = assert_text_only(self.worktree, inventory.files)
                if text_reason:
                    self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                      reason=text_reason)

                auto_resolved_files = resolve_result.resolved_files
                adaptations = resolve_result.adaptations
            except HarnessError as exc:
                if exc.kind == "llm-refusal":
                    self._restore_after_refusal(exc, pre_rebase_sha)
                raise
            except Exception as exc:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=f"unexpected error during auto-resolve: {exc}")

        # Step 8: TREE-EQUIVALENT proof — gate is conjunctive (stdout contains
        # TREE-EQUIVALENT AND rc == 0), because a diverged tree exits 0 with TREE DIVERGED
        try:
            proof_ok, proof_out, adapted = self._prove_with_adaptations(
                lostwork_path, key,
                resolved_files=auto_resolved_files, adaptations=adaptations,
                pre_rebase_sha=pre_rebase_sha, master_sha=master_sha,
            )
        except HarnessError as exc:
            if exc.kind == "llm-refusal":
                self._restore_after_refusal(exc, pre_rebase_sha)
            raise
        if not proof_ok:
            if not auto_resolved_files:
                return StackedRebaseResult(False, proof_out)
            # Step 8.5: one Opus rung fed the strict proof's full LOST list. proof_out is
            # the 400-char reason string when the adaptation path rejected; re-run strictly.
            from ..conflict_ladder import ladder_failure_reason
            _strict_ok, first_proof = self._run_proof(lostwork_path, key)
            adapt_trail = tuple(
                f"adaptation rejected: {p}" for p in proof_out.split(" | adaptation rejected: ", 1)[1:])
            try:
                outcome = self._run_stacked_lost_retry(
                    key=key, master_sha=master_sha, pre_rebase_sha=pre_rebase_sha,
                    lostwork_path=lostwork_path, conflicted=tuple(auto_resolved_files),
                    proof_out=first_proof)
            except HarnessError as exc:
                self.last_conflict_rung = "exhausted"
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=ladder_failure_reason(
                                      first_proof,
                                      adapt_trail + (f"ladder error: {exc.kind}: {exc.detail}",)))
            if outcome.refusal:
                self.last_conflict_rung = "exhausted"
                self._restore_after_refusal(outcome.refusal, pre_rebase_sha)
            if not outcome.rung:
                self.last_conflict_rung = "exhausted"
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=ladder_failure_reason(first_proof, adapt_trail + tuple(outcome.trail)))
            self.last_conflict_rung = outcome.rung
            self.last_conflict_rung_trail = "; ".join(outcome.trail)
            proof_out = outcome.proof_out
            auto_resolved_files = tuple(sorted(set(auto_resolved_files) | set(outcome.resolved_files)))
            adapted = ()  # the rung re-proved strictly; no adaptation relaxation applies

        # Step 9: manifest + notes + flag + reviewer via _record_resolution
        try:
            manifest_path, notes_path = self._record_resolution(
                key, branch, master_sha, auto_resolved_files,
                collapse_warn=collapse_warn, proof_out=proof_out, base_sha=ibl_base,
                adapted_lines=adapted, pre_rebase_sha=pre_rebase_sha,
            )
        except HarnessError as exc:
            if auto_resolved_files:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=exc.detail)
            raise
        except Exception as exc:
            if auto_resolved_files:
                self._abort_restore(pre_rebase_sha=pre_rebase_sha,
                                  reason=str(exc))
            raise HarnessError("rebase-conflict", str(exc))

        # A marker that survived the reconcile above describes content this run's own collapse
        # and replay just rewrote. Its recorded SHA is gone from history now, so the next
        # run would drop the hold with no CONFLICT-REVIEW=CLEAN verdict. Re-bind it to the
        # new HEAD. (_record_resolution already did so when a model resolved files.) Only a
        # SHA-bound "carried" marker is re-bound; an unknown one (malformed, legacy empty,
        # git error) stays untouched so appending a SHA cannot turn it into a droppable one.
        if not auto_resolved_files:
            self._rebind_carried_flag(branch, pre_rebase_sha)

        return StackedRebaseResult(
            resolved=True,
            reason="",
            post_resolution_sha=self.head(),
            base_sha=ibl_base,
            manifest_path=manifest_path,
            notes_path=notes_path,
            collapse_warn=collapse_warn,
            auto_resolved=bool(auto_resolved_files),
            resolved_files=auto_resolved_files,
            adapted_lines=adapted,
        )

    def capture_lostwork_pre(self, key: str) -> bool:
        """Pre-side capture for lostwork.sh. Must run BEFORE fetch/rebase."""
        pre = self._run_bytes("diff", self._merge_base("origin/master"))
        if not pre.strip():
            return False
        Path(lostwork_pre_path(key)).write_bytes(pre)
        return True

    def prove_lostwork(self, key: str) -> tuple[bool, str]:
        master_sha = self._run("rev-parse", "origin/master").strip()
        content = self._run(
            "show", f"{master_sha}:.claude/review-shared/scripts/lostwork.sh",
            check=False)
        if not content.strip():
            return False, "lostwork.sh not found at pinned master SHA"
        script = Path(f"/tmp/postplan-lostwork-{key}.sh")
        script.write_text(content)
        script.chmod(0o755)
        proc = subprocess.run(["bash", str(script), key],
                              capture_output=True, text=True, errors="replace",
                              cwd=self.worktree)
        ok = "TREE-EQUIVALENT" in proc.stdout and proc.returncode == 0
        return ok, cut_output((proc.stdout + proc.stderr).strip(), 400)

    def _remote_tip_is_head(self, remote: str, branch: str) -> tuple[bool, None]:
        """netretry landed check for push: True when refs/heads/<branch> on the
        remote already equals local HEAD. A failed read raises, so netretry stops
        and re-raises the push's original error."""
        rc, out = self._run_out("ls-remote", remote, f"refs/heads/{branch}")
        if rc != 0:
            raise HarnessError("push-failed", f"landed check: ls-remote failed: {cut_output(out, 200)}")
        tip = out.split()[0] if out.strip() else ""
        return (bool(tip) and tip == self.head(), None)

    def _rev_shas(self, *args: str) -> list[str]:
        rc, out = self._run_out(*args)
        if rc != 0:  # fail closed on an unreadable range
            raise HarnessError("push-failed", f"lost-commit check could not read history: {out[:300]}",
                               output=out)
        # _run_out may carry stderr warnings; keep full SHAs only.
        return [s for s in out.split() if len(s) == 40 and set(s) <= set("0123456789abcdef")]

    def _commits_push_would_drop(self, remote: str, branch: str, lease: str) -> list[str]:
        """Commits on the lease tip that this push would erase and this branch never held.

        The lease only proves the remote has not moved since the last fetch. A fetch that
        saw someone else's commits (a merged stacked child, backlog#2685) satisfies it.
        A commit is safe when HEAD, any past tip of this local branch, master, or the
        declared parent branch reaches it, or when one of those tips holds the same patch.
        That keeps rebases, amends, squashes and GitHub update-branch merges pushable.
        A clean merge commit is not listed itself; the commits it brings in are. A merge
        commit with its own edits (a conflict resolution, a hand edit) is listed too."""
        rc, _ = self._run_out("diff-tree", "--quiet", lease, "HEAD")
        if rc == 0:  # same tree: nothing to lose
            return []
        # A HEAD log also records detached visits and aborted rebases, so it proves nothing.
        rc, out = self._run_out("reflog", "show", "--format=%H",
                                f"refs/heads/{branch}")  # branch log only
        reflog = list(dict.fromkeys(
            s for s in out.split() if len(s) == 40)) if rc == 0 else []
        known = ["HEAD", *reflog]
        master_ref = f"refs/remotes/{remote}/master"
        rc, _ = self._run_out("rev-parse", "--verify", "--quiet", master_ref)
        known_base = [master_ref] if rc == 0 else []
        # A stacked branch also takes commits from its declared parent (name, or a legacy SHA).
        rc, out = self._run_out("config", "--get", f"branch.{branch}.iblBase")
        parent = out.strip() if rc == 0 else ""
        if parent not in ("", "master"):
            for ref in (f"refs/remotes/{remote}/{parent}", parent):
                rc, _ = self._run_out("rev-parse", "--verify", "--quiet", f"{ref}^{{commit}}")
                if rc == 0:
                    known_base.append(ref)  # parent commits stay on the parent
                    break
        at_risk = self._rev_shas("rev-list", "--no-merges", lease, "--not", *known, *known_base)
        for tip in known:
            if not at_risk:
                break
            unmatched = set(self._rev_shas(
                "rev-list", "--no-merges", "--cherry-pick", "--right-only",
                f"{tip}...{lease}", *(["--not", *known_base] if known_base else [])))
            at_risk = [s for s in at_risk if s in unmatched]
        merges = self._rev_shas("rev-list", "--merges", lease, "--not", *known, *known_base)
        dropped = at_risk + [m for m in merges if self._merge_has_own_edits(m)]
        # A remote squash gives new patch ids, but a tree this branch once had holds no new
        # work. gitutil.owned_remote_tip accepts such a tip before the local rebase.
        # `known` already covers a lease that is itself an old tip.
        # Tips run newest first. Once the lease builds on a tip, an equal tree from that tip
        # or an older one means somebody reverted this branch's work there, so stop looking.
        for tip in reflog[1:] if dropped else []:
            if any(self._is_ancestor(tip, base) for base in known_base):
                continue  # a reset to master or the parent: not this branch's own work
            if self._is_ancestor(tip, lease):
                break
            if self._run_out("diff-tree", "--quiet", tip, lease)[0] == 0:
                return []
        return dropped

    def _is_ancestor(self, old: str, new: str) -> bool:
        return self._run_out("merge-base", "--is-ancestor", old, new)[0] == 0

    def _merge_has_own_edits(self, sha: str) -> bool:
        """True when the merge commit differs from what git's own merge of its parents gives.
        No commit list shows such an edit, so a push that drops the merge loses it."""
        try:
            return bool(self._run("show", "--remerge-diff", "--format=", sha).strip())
        except HarnessError as exc:  # fail closed: an unreadable merge may hold edits
            raise HarnessError("push-failed", f"lost-commit check could not read merge {sha[:12]}: "
                               f"{exc}"[:400]) from exc

    def push(self) -> None:
        if not self.push_remote:
            raise HarnessError("push-disabled",
                               "no isolated push remote configured; live push requires install approval")
        branch = self.branch()
        if branch == "HEAD":
            raise HarnessError("push-failed", "detached HEAD: refusing to push without a branch name")
        remote = self.push_remote
        lease = self._run("rev-parse", "--verify", "--quiet",
                          f"refs/remotes/{remote}/{branch}", check=False).strip()
        if not lease:
            def _lease_read() -> str:
                rc, out = self._run_out("ls-remote", remote, f"refs/heads/{branch}")
                if rc != 0:
                    if netretry.is_remote_unreachable(("ls-remote",), out):
                        raise HarnessError(netretry.REMOTE_UNREACHABLE_KIND,
                                           f"lease read failed for {remote}/{branch}: {cut_output(out, 400)}",
                                           output=out)
                    raise HarnessError("push-failed",
                                       f"lease read failed for {remote}/{branch}: {cut_output(out, 400)}",
                                       output=out)
                return out
            out = netretry.call(_lease_read, label=f"git ls-remote {remote} (lease)")
            if out.strip():
                sha = out.strip().split()[0]
                raise HarnessError("push-failed",
                                   f"stale-lease: {remote} holds refs/heads/{branch} ({sha}) "
                                   f"but this worktree has no refs/remotes/{remote}/{branch}")
            lease = _ZERO_SHA

        if lease != _ZERO_SHA:
            would_drop = self._commits_push_would_drop(remote, branch, lease)
            if would_drop:
                shown = ", ".join(s[:12] for s in would_drop[:5])
                raise HarnessError(
                    "remote-head-diverged",  # terminal: never retried as a stale lease
                    f"{remote}/{branch} ({lease[:12]}) holds {len(would_drop)} commit(s) this "
                    f"branch never had: {shown}. Pushing would erase them. "
                    f"Run `git rebase {remote}/{branch}`, then re-run post-plan.")

        def _push_once() -> None:
            rc, out = self._run_out("push", f"--force-with-lease=refs/heads/{branch}:{lease}",
                                    remote, f"HEAD:refs/heads/{branch}")
            if rc != 0:
                _raise_if_plan_rows(
                    out, f"git push --force-with-lease=refs/heads/{branch}:{lease} {remote} HEAD:refs/heads/{branch}")
                if any(m in out for m in _LOCAL_GATE_MARKERS):
                    raise HarnessError("local-gate", f"git push: {cut_output(out, 600)}",
                                       cmd=f"git push --force-with-lease=refs/heads/{branch}:{lease} {remote} HEAD:refs/heads/{branch}",
                                       output=out)
                if netretry.is_remote_unreachable(("push",), out):
                    raise HarnessError(netretry.REMOTE_UNREACHABLE_KIND, cut_output(out, 600),
                                       cmd=f"git push --force-with-lease=refs/heads/{branch}:{lease} {remote} HEAD:refs/heads/{branch}",
                                       output=out)
                raise HarnessError("push-failed", cut_output(out, 600),
                                   cmd=f"git push --force-with-lease=refs/heads/{branch}:{lease} {remote} HEAD:refs/heads/{branch}",
                                   output=out)

        netretry.call(_push_once, label=f"git push {remote} {branch}",
                      landed=lambda: self._remote_tip_is_head(remote, branch))

    def push_ff(self) -> str:
        if not self.push_remote:
            raise HarnessError("push-disabled",
                               "no isolated push remote configured; live push requires install approval")
        branch = self.branch()
        if branch == "HEAD":
            raise HarnessError("push-failed", "detached HEAD: refusing to push without a branch name")
        remote = self.push_remote

        def _push_once() -> None:
            rc, out = self._run_out("push", remote, f"HEAD:refs/heads/{branch}")
            if rc != 0:
                _raise_if_plan_rows(out, f"git push {remote} HEAD:refs/heads/{branch}")
                if any(m in out for m in _LOCAL_GATE_MARKERS):
                    raise HarnessError("local-gate", f"git push: {cut_output(out, 600)}",
                                       cmd=f"git push {remote} HEAD:refs/heads/{branch}", output=out)
                if netretry.is_remote_unreachable(("push",), out):
                    raise HarnessError(netretry.REMOTE_UNREACHABLE_KIND, cut_output(out, 600),
                                       cmd=f"git push {remote} HEAD:refs/heads/{branch}", output=out)
                raise HarnessError("push-failed", cut_output(out, 600),
                                   cmd=f"git push {remote} HEAD:refs/heads/{branch}", output=out)

        netretry.call(_push_once, label=f"git push {remote} {branch} (ff)",
                      landed=lambda: self._remote_tip_is_head(remote, branch))
        return self.head()


class ReplayGit:
    """Point-in-time state reconstructed from a historical trace fixture."""

    def __init__(self, fixture: dict):
        self.fx = fixture
        self.commit_messages: list[str] = []
        self.pushes = 0
        self.ff_pushes = 0
        self.meta_checks_calls: list[tuple[str, int]] = []
        self.drops: list[str] = []
        self.extra_dirty: list[str] = []      # paths a test wrote on disk (conformance fixer)
        self.restored: list[list[str]] = []   # restore_paths() calls, in order
        self.unstaged: list[list[str]] = []   # unstage_paths() calls, in order

    def branch(self) -> str:
        return self.fx.get("slug", "unknown-branch")

    def merge_target(self) -> str:
        return self.fx.get("merge_target", "origin/master")

    def review_base(self) -> ReviewBase:
        parent = self.fx.get("review_base_parent")
        if not parent:
            return MASTER_REVIEW_BASE
        return ReviewBase(self.fx.get("review_base_ref", "origin/master"), parent)

    def _copy_ref(self) -> str:
        return self.fx.get("copy_base_ref", "replay-copy-base")

    def copy_base(self) -> ReviewBase:
        """MASTER_REVIEW_BASE unless the fixture sets copy_base_parent."""
        parent = self.fx.get("copy_base_parent")
        if not parent:
            return MASTER_REVIEW_BASE
        return ReviewBase(self._copy_ref(), parent)

    def stage_all(self) -> None:
        return

    def is_dirty(self) -> bool:
        # the Phase 2 commit leaves the replay tree clean, as it does live
        return (bool(self.fx.get("worktree_diff")) and not self.commit_messages) \
            or bool(self.extra_dirty)

    def dirty_paths(self) -> list[str]:
        """The fixture's uncommitted paths (until a commit cleans them, as is_dirty() does)
        plus whatever a test appended to `extra_dirty`."""
        out: list[str] = []
        if not self.commit_messages:
            for m in re.finditer(r"^diff --git a/\S+ b/(\S+)$",
                                 self.fx.get("worktree_diff") or "", re.MULTILINE):
                if m.group(1) not in out:
                    out.append(m.group(1))
        for p in self.extra_dirty:
            if p not in out:
                out.append(p)
        return out

    def restore_paths(self, paths) -> None:
        self.restored.append(list(paths))

    def unstage_paths(self, paths) -> None:
        self.unstaged.append(list(paths))

    def strip_head_paths(self, sha: str, paths) -> str:
        """Record the strip; replay has no tree to move. Returns "" like a successful strip."""
        self.__dict__.setdefault("stripped", []).append(list(paths))
        return ""

    def diff_vs_base(self, base: str = "origin/master") -> str:
        if "writer_diff" in self.fx and base == self._copy_ref():
            return self.fx["writer_diff"]
        return self.fx.get("diff") or self.fx.get("worktree_diff") or ""

    def own_change_diff(self, base: str = "origin/master") -> str:
        return self.fx.get("own_change_diff", "")

    def working_diff(self) -> str:
        return self.fx.get("worktree_diff") or self.fx.get("diff") or ""

    def has_changes_to_commit(self) -> bool:
        # Historical fixtures all model a run that commits, so absent means True.
        return not self.fx.get("clean_tree", False)

    def branch_head_subject(self, base: str = "origin/master") -> str:
        return self.fx.get("head_subject", "")

    def changed_files(self, base: str = "origin/master") -> list[str]:
        if "writer_files" in self.fx and base == self._copy_ref():
            return list(self.fx["writer_files"])
        from ..classify import files_from_diff
        return files_from_diff(self.diff_vs_base())

    def conformance_files(self, base: str = "origin/master") -> list[str]:
        """`changed_files(base)` plus the OLD path of every rename in the fixture diff.

        Built ON TOP of `changed_files` on purpose: replay test fakes override
        `changed_files` to inject a touched-path list (test_runner_replay._TwoCallGit,
        test_fidelity_remediation._GateEditGit, test_fidelity_rounds._CountingGit), and
        this delegation keeps their injected list flowing into the conformance check
        without each fake having to learn a second method. Deleted files are already
        in `changed_files` (b-side of the header) and stay counted.
        """
        from ..classify import rename_sources_from_diff
        out = list(self.changed_files(base))
        for src in rename_sources_from_diff(self.diff_vs_base()):
            if src not in out:
                out.append(src)
        return out

    def read_worktree_file(self, path: str) -> str | None:
        """Replay has no tree to read; fail closed so a replayed MISSING-METHOD never clears."""
        return None

    def modified_files(self, base: str = "origin/master") -> list[str]:
        if "writer_modified" in self.fx and base == self._copy_ref():
            return list(self.fx["writer_modified"])
        from ..classify import modified_files_from_diff
        return modified_files_from_diff(self.diff_vs_base())

    def commit_all(self, message: str) -> str:
        self.commit_messages.append(message)
        self.extra_dirty = []   # a commit sweeps the test-written paths, as `git add -A` does live
        return "replay-sha-" + self.fx.get("slug", "x")[:12]

    def drop_commit(self, pre: str) -> str:
        """Record the undo; replay has no tree to move. Returns "" like a successful reset."""
        self.drops.append(pre)
        return ""

    def head(self) -> str:
        return self.fx.get("head_sha") or ""

    def head_tree(self) -> str:
        trees = self.fx.get("head_trees")
        if trees:
            return trees[min(len(self.commit_messages), len(trees) - 1)]
        # no fixture trees: synthesise one that advances with each replay commit, so a
        # replay commit invalidates a prior review exactly as a live commit does
        return format(len(self.commit_messages), "040x")

    def push(self) -> None:  # replay: recorded as a count; ghad records PR intents
        self.pushes += 1
        return

    def push_ff(self) -> str:  # replay: recorded as a count; no remote, so return ""
        self.ff_pushes += 1
        return ""

    def predict_rebase_conflict(self, base: str = "origin/master") -> tuple:
        # Replay mode has no live repo to probe; report clean so the probe is a no-op.
        return ()

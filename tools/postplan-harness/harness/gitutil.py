"""Remote-head reconciliation primitives for the post-plan harness.

Four pure-git/gh helpers plus one composite decision function, reconcile_remote_head,
that returns match | synced | diverged. Every guarded site calls that one function so
the decision tree exists once.

content_equivalent answers "same tree"; patch_series_equivalent answers "same patch series
rebased onto newer master". Both must fail closed.
"""
from __future__ import annotations

import json
import logging
import os
import re
import subprocess
import time
from dataclasses import dataclass

from harness import netretry, public_cut
from harness.state import HarnessError

log = logging.getLogger("harness.gitutil")

GH_TIMEOUT = 30
GIT_TIMEOUT = 120


def _default_run_git(args: list[str], cwd: str) -> subprocess.CompletedProcess:
    return subprocess.run(["git", *args], cwd=cwd, capture_output=True,
                          text=True, timeout=GIT_TIMEOUT)


def remote_head_matches(pr_number, local_sha, *, gh_cmd=None,
                        confirm_tries=3, confirm_wait=5.0,
                        sleep=None) -> tuple[bool, str]:
    """Check whether the GitHub PR's head SHA matches local_sha.

    Returns (True, remote_sha) when they match (or on API errors — fail safe).
    Returns (False, remote_sha) when a mismatch persists across confirm_tries.
    """
    if not pr_number or not local_sha:
        return (True, "")
    argv = list(gh_cmd or ["gh"]) + [
        "pr", "view", str(pr_number), "--json", "headRefOid", "--jq", ".headRefOid"
    ]
    remote = ""
    for attempt in range(confirm_tries):
        try:
            result = subprocess.run(argv, capture_output=True, text=True,
                                    timeout=GH_TIMEOUT)
            if result.returncode != 0 or not result.stdout.strip():
                log.warning("remote_head_matches: gh pr view failed (rc=%s) — treating as match",
                            result.returncode)
                return (True, "")
            remote = result.stdout.strip()
        except (subprocess.TimeoutExpired, OSError) as e:
            log.warning("remote_head_matches: gh pr view error (%s) — treating as match", e)
            return (True, "")
        if remote == local_sha:
            return (True, remote)
        if attempt < confirm_tries - 1:
            (sleep or time.sleep)(confirm_wait)
    return (False, remote)


def _note_not_compared(errors, helper: str, why) -> None:
    """Record that a comparison could not run. The helper still returns its fail-closed
    value; that value with nothing recorded means it compared and the answer was no."""
    if isinstance(why, subprocess.TimeoutExpired):
        # str(TimeoutExpired) is a Python list of the whole command.
        cmd = why.cmd if isinstance(why.cmd, (list, tuple)) else [why.cmd]
        what = " ".join(os.path.basename(str(c)) if i == 0 else str(c) for i, c in enumerate(cmd[:2]))
        why = f"{what} did not finish within {why.timeout:g} seconds"
    if errors is not None:
        errors.append(f"{helper}: {why}")


def _noting_failures(run, errors, helper: str):
    """`run`, with every git command that broke recorded in `errors`. Exit 1 is an answer
    from merge-base, and from merge-tree when it printed the conflicted tree. Any other
    failure (missing object, full disk) means nothing was compared."""
    def call(args, cwd):
        r = run(args, cwd)
        answered = r.returncode == 1 and (
            args[0] == "merge-base" or (args[0] == "merge-tree" and r.stdout.strip()))
        if r.returncode != 0 and not answered:
            first = ((getattr(r, "stderr", "") or "").strip().splitlines() or [""])[0]
            _note_not_compared(errors, helper, f"git {args[0]} exited {r.returncode}"
                               + (f": {first}" if first else ""))
        return r
    return call


def _fetch_failure(r) -> str:
    err = (getattr(r, "stderr", "") or "").strip()
    return "git fetch origin failed: " + (err.splitlines()[0] if err else f"git exited {r.returncode}")


def content_equivalent(local_sha, remote_sha, worktree, *, run_git=None, errors=None) -> bool:
    """True iff the two commits have identical tree hashes (exact tree equality)."""
    if not local_sha or not remote_sha:
        return False
    if local_sha == remote_sha:
        return True
    _run = run_git or _default_run_git
    try:
        fetch_r = netretry.call_rc(lambda: _run(["fetch", "origin"], worktree), label="git fetch origin")
        if fetch_r.returncode != 0:
            log.warning("content_equivalent: git fetch failed — treating as not equivalent")
            _note_not_compared(errors, "content_equivalent", _fetch_failure(fetch_r))
            return False
        _run = _noting_failures(_run, errors, "content_equivalent")
        t_l = _run(["rev-parse", "--verify", f"{local_sha}^{{tree}}"], worktree)
        t_r = _run(["rev-parse", "--verify", f"{remote_sha}^{{tree}}"], worktree)
        if (t_l.returncode != 0 or not t_l.stdout.strip() or
                t_r.returncode != 0 or not t_r.stdout.strip()):
            return False
        return t_l.stdout.strip() == t_r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "content_equivalent", e)
        return False


# One pairing line of `git range-diff` output: "<n>:  <sha> <marker> <n>:  <sha> <subject>".
# Interdiff body lines under a "!" pairing are indented and never match.
_RANGE_DIFF_LINE = re.compile(r"^\s*(\d+|-):\s+\S+\s+([=!<>])\s+(\d+|-):\s+\S+")


def _parse_range_diff(text: str) -> list[tuple[str, str, str]]:
    """(left_index, marker, right_index) for every pairing line in range-diff output."""
    out = []
    for line in text.splitlines():
        m = _RANGE_DIFF_LINE.match(line)
        if m:
            out.append((m.group(1), m.group(2), m.group(3)))
    return out


def _series_all_equal(pairs, expected_count: int) -> bool:
    """True iff range-diff paired exactly expected_count commits, every pair is '=',
    and pair k pairs left commit k with right commit k (no reordering)."""
    if expected_count < 1 or len(pairs) != expected_count:
        return False
    for pos, (left, marker, right) in enumerate(pairs, start=1):
        if marker != "=" or left != str(pos) or right != str(pos):
            return False
    return True


def patch_series_equivalent(local_sha, remote_sha, worktree, *, run_git=None,
                            master_ref="origin/master", errors=None) -> bool:
    """True iff remote_sha is the same patch series as local_sha rebased onto a newer
    master. Every arm fails closed: any git rc != 0, unparseable output, timeout or
    OSError returns False.

    Arms, in order:
      1. bl = merge-base(local, master), br = merge-base(remote, master) both resolve.
      2. bl and br are ancestors of master, and bl is an ancestor of br (remote base
         is at or after the local base — a rebase onto *newer* master, never older).
      3. rev-list --count bl..local == rev-list --count br..remote, and >= 1.
      4. git range-diff bl..local br..remote pairs every commit '=' in position
         (same patch, same message, same order). '!', '<', '>' or a cross-position
         pairing all fail.

    Not proof of equal content: range-diff prints '=' for two different edits of one
    binary file. A caller that adopts remote_sha also needs _same_tree_on_remote_base.
    """
    if not local_sha or not remote_sha:
        return False
    _run = run_git or _default_run_git

    def _text(r):
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else ""

    try:
        fetch_r = netretry.call_rc(lambda: _run(["fetch", "origin"], worktree), label="git fetch origin")
        if fetch_r.returncode != 0:
            log.warning("patch_series_equivalent: git fetch failed — treating as not equivalent")
            _note_not_compared(errors, "patch_series_equivalent", _fetch_failure(fetch_r))
            return False
        _run = _noting_failures(_run, errors, "patch_series_equivalent")
        bl = _text(_run(["merge-base", local_sha, master_ref], worktree))
        br = _text(_run(["merge-base", remote_sha, master_ref], worktree))
        if not bl or not br:
            return False
        for anc, desc in ((bl, master_ref), (br, master_ref), (bl, br)):
            if _run(["merge-base", "--is-ancestor", anc, desc], worktree).returncode != 0:
                return False
        n_l = _text(_run(["rev-list", "--count", f"{bl}..{local_sha}"], worktree))
        n_r = _text(_run(["rev-list", "--count", f"{br}..{remote_sha}"], worktree))
        try:
            n, nr = int(n_l), int(n_r)
        except ValueError:
            return False
        if n < 1 or n != nr:
            return False
        rd = _run(["range-diff", "--no-color", f"{bl}..{local_sha}", f"{br}..{remote_sha}"],
                  worktree)
        if rd.returncode != 0:
            return False
        return _series_all_equal(_parse_range_diff(rd.stdout), n)
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "patch_series_equivalent", e)
        return False


# Longest stack of GitHub "Update branch" merges update_branch_merge_equivalent will walk
# from remote_sha down to expected_sha. Each cron tick or button press adds one merge; a
# post-plan run sees at most a handful. A longer chain fails closed (stays diverged).
UPDATE_BRANCH_MERGE_CHAIN_CAP = 10


def update_branch_merge_equivalent(expected_sha, remote_sha, worktree, *, run_git=None,
                                   master_ref="origin/master", errors=None) -> bool:
    """True iff remote_sha is a stack of 1..UPDATE_BRANCH_MERGE_CHAIN_CAP GitHub
    "Update branch" merges of master sitting on expected_sha (what
    .github/workflows/update-behind-prs.yml and the PR-page button produce; a cron
    tick plus a button press, or two cron ticks, stack two merges).
    Every arm fails closed: any git rc != 0, unparseable output, timeout or OSError
    returns False.

    Arm 1 runs once: git fetch origin succeeds (remote_sha and master_ref must be
    local). Then the walk starts at current = remote_sha and, for each commit,
    checks arms 2-4 before stepping to parents[0]:
      2. current has exactly two parents (rev-list --parents -n 1).
      3. parents[1] is an ancestor of master_ref (the merged-in side is master, not
         an arbitrary branch).
      4. git merge-tree --write-tree parents[0] parents[1] exits 0 (clean merge) and
         the tree it prints equals current^{tree}: the merge commit carries exactly
         the mechanical merge result and nothing else (no evil merge, no conflict
         resolution).
    The walk returns True when a commit that passed arms 2-4 has
    parents[0] == expected_sha. Otherwise current = parents[0] and the walk repeats.
    A commit failing any arm anywhere in the chain returns False. A chain that has
    not reached expected_sha after UPDATE_BRANCH_MERGE_CHAIN_CAP merges returns
    False (logged).
    """
    if not expected_sha or not remote_sha:
        return False
    _run = run_git or _default_run_git

    def _text(r):
        return r.stdout.strip() if r.returncode == 0 and r.stdout.strip() else ""

    try:
        fetch_r = netretry.call_rc(lambda: _run(["fetch", "origin"], worktree), label="git fetch origin")
        if fetch_r.returncode != 0:
            log.warning("update_branch_merge_equivalent: git fetch failed — treating as not equivalent")
            _note_not_compared(errors, "update_branch_merge_equivalent", _fetch_failure(fetch_r))
            return False
        _run = _noting_failures(_run, errors, "update_branch_merge_equivalent")
        current = remote_sha
        for depth in range(1, UPDATE_BRANCH_MERGE_CHAIN_CAP + 1):
            parts = _text(_run(["rev-list", "--parents", "-n", "1", current], worktree)).split()
            if len(parts) != 3:
                return False
            _, p1, p2 = parts
            if _run(["merge-base", "--is-ancestor", p2, master_ref], worktree).returncode != 0:
                return False
            mt = _run(["merge-tree", "--write-tree", p1, p2], worktree)
            if mt.returncode != 0:
                return False
            merged_tree = mt.stdout.strip().splitlines()[0].strip() if mt.stdout.strip() else ""
            current_tree = _text(_run(["rev-parse", f"{current}^{{tree}}"], worktree))
            if not merged_tree or not current_tree or merged_tree != current_tree:
                return False
            if p1 == expected_sha:
                if depth > 1:
                    log.info("update_branch_merge_equivalent: absorbed %d stacked update-branch merges", depth)
                return True
            current = p1
        log.warning("update_branch_merge_equivalent: update-branch merge chain exceeds cap %d"
                    " without reaching expected sha — treating as not equivalent",
                    UPDATE_BRANCH_MERGE_CHAIN_CAP)
        return False
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "update_branch_merge_equivalent", e)
        return False


# Longest run of merged stacked child PRs stacked_child_merge_equivalent walks from
# expected_sha to remote_sha. A longer run fails closed (stays diverged).
STACKED_CHILD_CHAIN_CAP = 10


def _merged_child_pr(sha, branch, worktree, *, gh_cmd=None, errors=None):
    """Number of the one PR whose merge commit is sha and whose base is branch.
    None on any doubt: gh error, timeout, non-JSON, no PR, open PR, other base.
    A lookup that got no usable list is recorded in errors; a list without that PR is a no."""
    def unknown(why):
        _note_not_compared(errors, "stacked_child_merge_equivalent", why)
        return None
    argv = list(gh_cmd or ["gh"]) + ["api", f"repos/{{owner}}/{{repo}}/commits/{sha}/pulls"]
    try:
        r = subprocess.run(argv, cwd=worktree, capture_output=True, text=True,
                           timeout=GH_TIMEOUT)
        if r.returncode != 0:
            first = (r.stderr.strip().splitlines() or [""])[0]
            return unknown(f"gh api exited {r.returncode}" + (f": {first}" if first else ""))
        pulls = json.loads(r.stdout)
    except (subprocess.TimeoutExpired, OSError) as e:
        return unknown(e)
    except ValueError:  # empty or non-JSON
        return unknown("gh api did not answer with JSON")
    if not isinstance(pulls, list):
        return unknown("gh api did not answer with a list of PRs")
    hits = [p for p in pulls
            if isinstance(p, dict)
            and p.get("merge_commit_sha") == sha
            and p.get("merged_at")
            and isinstance(p.get("base"), dict)
            and p["base"].get("ref") == branch
            and isinstance(p.get("number"), int)]
    if len(hits) != 1:
        return None
    return hits[0]["number"]


def stacked_child_merge_equivalent(expected_sha, local_sha, remote_sha, branch, worktree, *,
                                   run_git=None, gh_cmd=None, errors=None) -> tuple[int, ...]:
    """PR numbers when remote_sha is expected_sha plus 1..STACKED_CHILD_CHAIN_CAP
    commits, each the merge commit of a MERGED PR whose base is branch (a stacked
    child PR merged into this PR's branch). Empty tuple = not this case.
    Every arm fails closed: local_sha != expected_sha (unpushed local work that a
    reset would drop), git fetch rc != 0, expected_sha not an ancestor of
    remote_sha, an empty or over-cap range, any git timeout or OSError, and any
    commit _merged_child_pr cannot tie to exactly one merged child PR."""
    if not expected_sha or not remote_sha or not branch or local_sha != expected_sha:
        return ()
    _run = run_git or _default_run_git
    try:
        fetch_r = netretry.call_rc(lambda: _run(["fetch", "origin"], worktree), label="git fetch origin")
        if fetch_r.returncode != 0:
            log.warning("stacked_child_merge_equivalent: git fetch failed — treating as not equivalent")
            _note_not_compared(errors, "stacked_child_merge_equivalent", _fetch_failure(fetch_r))
            return ()
        _run = _noting_failures(_run, errors, "stacked_child_merge_equivalent")
        if _run(["merge-base", "--is-ancestor", expected_sha, remote_sha], worktree).returncode != 0:
            return ()
        rl = _run(["rev-list", "--reverse", f"{expected_sha}..{remote_sha}"], worktree)
        if rl.returncode != 0:
            return ()
        commits = rl.stdout.split()
        if not commits or len(commits) > STACKED_CHILD_CHAIN_CAP:
            return ()
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "stacked_child_merge_equivalent", e)
        return ()
    prs = []
    for c in commits:
        n = _merged_child_pr(c, branch, worktree, gh_cmd=gh_cmd, errors=errors)
        if n is None:  # not a merged child PR of this branch
            return ()
        prs.append(n)
    return tuple(prs)  # every commit is a merged child PR


REMOTE_DIVERGED_KIND = "remote-head-diverged"   # the remote holds content this folder does not
UNCOMMITTED_KIND = "uncommitted-edits"          # sync refused to protect work in the folder
SYNC_FAILED_KIND = "sync-failed"                # git could not compare or update the folder
UNCHECKED_HEAD_KIND = "unchecked-remote-head"   # the folder was moved to a pushed commit nobody checked
REMOTE_HEAD_KINDS = (REMOTE_DIVERGED_KIND, UNCOMMITTED_KIND, SYNC_FAILED_KIND, UNCHECKED_HEAD_KIND)

# How `reset --keep` words a refusal that protects work in the folder. An unstaged
# edit is reported as "not uptodate", not "would be overwritten". An untracked folder
# where the remote tracks a file is "would lose untracked files in them".
_LOCAL_WORK_REFUSALS = ("would be overwritten", "not uptodate", "would lose untracked files")


def sync_to_remote(branch, worktree, *, run_git=None) -> str:
    """Reset the worktree HEAD to origin/<branch>. Precondition: one of
    content_equivalent, update_branch_merge_equivalent or stacked_child_merge_equivalent
    is True, or patch_series_equivalent and _same_tree_on_remote_base both are."""
    _run = run_git or _default_run_git
    try:
        netretry.call_rc(lambda: _run(["fetch", "origin"], worktree), label="git fetch origin")
        # --keep, unlike --hard, refuses to overwrite an untracked file. It still
        # overwrites a file that .gitignore lists.
        reset_r = _run(["reset", "--keep", f"origin/{branch}"], worktree)
        if reset_r.returncode != 0:
            # No cmd: the failed command is a reset, which must not reach the owner.
            err = (reset_r.stderr or "").strip()
            if any(m in err for m in _LOCAL_WORK_REFUSALS):
                raise HarnessError(UNCOMMITTED_KIND,
                                    f"sync refused: could not update to origin/{branch}: "
                                    + public_cut.cut(err, 200),
                                    output=err)
            # git prints the cause first and generic advice last; keep the cause.
            cause = err.splitlines()[0] if err else f"git exited {reset_r.returncode}"
            raise HarnessError(SYNC_FAILED_KIND,
                                f"could not update to origin/{branch}: {cause}",
                                output=cause)
        head_r = _run(["rev-parse", "HEAD"], worktree)
        head = head_r.stdout.strip()
        if head_r.returncode != 0 or not head:
            # "" would read as synced to the caller, or as push disabled.
            err = (head_r.stderr or "").strip()
            why = (err.splitlines()[0] if err
                   else f"git exited {head_r.returncode}" if head_r.returncode != 0
                   else "git printed no commit id")
            cause = f"could not read HEAD after the update: {why}"
            raise HarnessError(SYNC_FAILED_KIND,
                                f"could not update to origin/{branch}: {cause}",
                                output=cause)
        return head
    except HarnessError:
        raise
    except (subprocess.TimeoutExpired, OSError) as e:
        # str(TimeoutExpired) holds the whole command; see "No cmd" above.
        cause = (f"git did not finish within {e.timeout:g} seconds"
                 if isinstance(e, subprocess.TimeoutExpired) else str(e))
        raise HarnessError(SYNC_FAILED_KIND, f"could not update to origin/{branch}: {cause}",
                           output=cause) from e


def tracking_sha(branch, worktree, *, run_git=None, remote="origin") -> str:
    """SHA of refs/remotes/<remote>/<branch>, or "" (first push: no tracking ref yet)."""
    _run = run_git or _default_run_git
    try:
        r = _run(["rev-parse", "--verify", "--quiet",
                  f"refs/remotes/{remote}/{branch}"], worktree)
        if r.returncode != 0:
            return ""
        return r.stdout.strip()
    except (subprocess.TimeoutExpired, OSError):
        return ""


_ABSENT_REF = "0" * 40   # update-ref old-value meaning "ref must not exist"


def probe_remote_tip(remote, branch, worktree, *, run_git=None) -> tuple[bool, str]:
    """Live tip of <remote>/refs/heads/<branch>, fetched WITHOUT moving
    refs/remotes/<remote>/<branch>. `--refmap=` (empty) disables git's
    opportunistic remote-tracking update, so a tip we have not vetted never
    becomes the lease of a later push. Returns (True, sha); (True, "") when the
    remote has no such branch; (False, "") on any git failure, timeout, or when
    the fetched FETCH_HEAD disagrees with ls-remote (the tip moved mid-probe)."""
    _run = run_git or _default_run_git
    try:
        ls = netretry.call_rc(lambda: _run(["ls-remote", remote, f"refs/heads/{branch}"], worktree),
                              label="git ls-remote")
        if ls.returncode != 0:
            return False, ""
        if not ls.stdout.strip():
            return True, ""
        ls_sha = ls.stdout.strip().split()[0]
        f = netretry.call_rc(
            lambda: _run(["fetch", "--no-tags", "--refmap=", remote, f"refs/heads/{branch}"],
                         worktree),
            label="git fetch (probe)")
        if f.returncode != 0:
            return False, ""
        r = _run(["rev-parse", "--verify", "--quiet", "FETCH_HEAD^{commit}"], worktree)
        sha = r.stdout.strip() if r.returncode == 0 else ""
        if not sha or sha != ls_sha:
            return False, ""
        return True, sha
    except (subprocess.TimeoutExpired, OSError):
        return False, ""


def _rebased_unchanged(local_sha, remote_sha, worktree, *, run_git=None, errors=None) -> bool:
    """True iff remote_sha is local_sha's patch series on newer master with the content
    that a clean merge gives, binary files included."""
    return (patch_series_equivalent(local_sha, remote_sha, worktree, run_git=run_git, errors=errors)
            and _same_tree_on_remote_base(local_sha, remote_sha, worktree, run_git=run_git,
                                          errors=errors))


def owned_remote_tip(lease_sha, local_sha, remote_sha, worktree, *, run_git=None,
                     errors=None) -> str:
    """Why remote_sha carries no work this worktree lacks, or "" when it might.
    local_sha must be the PRE-rebase HEAD. origin/master must already be fresh:
    the patch-series and update-branch arms read it. lease_sha "" (no tracking
    ref) skips the lease arms. Every arm is the existing fail-closed helper."""
    if not remote_sha:
        return ""
    if content_equivalent(local_sha, remote_sha, worktree, run_git=run_git, errors=errors):
        return "tree-equivalent to local HEAD"
    if _rebased_unchanged(local_sha, remote_sha, worktree, run_git=run_git, errors=errors):
        return "local HEAD's patch series rebased onto newer master"
    if lease_sha:
        if content_equivalent(lease_sha, remote_sha, worktree, run_git=run_git, errors=errors):
            return "tree-equivalent to the lease"
        if _rebased_unchanged(lease_sha, remote_sha, worktree, run_git=run_git, errors=errors):
            return "the lease's patch series rebased onto newer master"
        if update_branch_merge_equivalent(lease_sha, remote_sha, worktree,
                                          run_git=run_git, errors=errors):
            return "update-branch merge of master onto the lease"
    return ""


def adopt_tracking_ref(remote, branch, new_sha, old_sha, worktree, *,
                       run_git=None) -> bool:
    """Compare-and-swap refs/remotes/<remote>/<branch> from old_sha ("" = must be
    absent) to new_sha. False when the ref no longer holds old_sha or git fails."""
    _run = run_git or _default_run_git
    try:
        r = _run(["update-ref", "-m", "postplan: adopt owned remote tip",
                  f"refs/remotes/{remote}/{branch}", new_sha, old_sha or _ABSENT_REF],
                 worktree)
        return r.returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


def restore_tracking_ref(remote, branch, lease_sha, worktree, *, run_git=None) -> bool:
    """Put refs/remotes/<remote>/<branch> back to lease_sha, or delete it when
    lease_sha is "" (it did not exist). content_equivalent, patch_series_equivalent
    and update_branch_merge_equivalent each run a plain `git fetch origin`, and the
    default refspec writes the remote tip into the tracking ref as a side effect.
    A foreign tip must not stay there, or the next push or re-run leases on it.
    Unconditional on purpose: the caller has just decided the tip is not owned."""
    _run = run_git or _default_run_git
    ref = f"refs/remotes/{remote}/{branch}"
    try:
        args = (["update-ref", "-m", "postplan: restore lease after rejected tip",
                 ref, lease_sha] if lease_sha else ["update-ref", "-d", ref])
        return _run(args, worktree).returncode == 0
    except (subprocess.TimeoutExpired, OSError):
        return False


@dataclass
class Reconcile:
    action: str          # "match" | "synced" | "stacked-child" | "diverged"
    remote_sha: str
    evidence: str
    child_prs: tuple[int, ...] = ()   # merged stacked child PRs; set only for "stacked-child"
    error_kind: str = "remote-head-diverged"   # HarnessError kind to raise when "diverged"


def local_has_nothing_unpushed(local_sha, expected_sha, worktree, *, run_git=None, errors=None) -> bool:
    """True iff local_sha equals expected_sha or is an ancestor of it, so the
    worktree holds no commit the last pushed head lacks. Any git error, timeout
    or OSError returns False (assume local work exists)."""
    if not local_sha or not expected_sha:
        return False
    if local_sha == expected_sha:
        return True
    _run = _noting_failures(run_git or _default_run_git, errors, "local_has_nothing_unpushed")
    try:
        return _run(["merge-base", "--is-ancestor", local_sha, expected_sha],
                    worktree).returncode == 0
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "local_has_nothing_unpushed", e)
        return False


def tracked_tree_is_clean(worktree, *, run_git=None) -> bool:
    """True iff no tracked file has a staged or unstaged edit. Untracked files are
    ignored here; sync_to_remote's `reset --keep` refuses to overwrite them. Any
    git error, timeout or OSError returns False (assume edits exist)."""
    _run = run_git or _default_run_git
    try:
        r = _run(["status", "--porcelain", "--untracked-files=no"], worktree)
    except (subprocess.TimeoutExpired, OSError):
        return False
    return r.returncode == 0 and not r.stdout.strip()


def _same_tree_on_remote_base(expected_sha, remote_sha, worktree, *, run_git=None,
                              master_ref="origin/master", errors=None) -> bool:
    """True iff remote_sha's tree is the clean mechanical merge of expected_sha with the
    master commit remote_sha sits on. range-diff prints "=" for two different edits of
    one binary file, so patch_series_equivalent alone cannot prove the content matches.
    The caller has already fetched. Any git failure or conflict returns False."""
    _run = _noting_failures(run_git or _default_run_git, errors, "_same_tree_on_remote_base")
    try:
        base = _run(["merge-base", remote_sha, master_ref], worktree)
        if base.returncode != 0 or not base.stdout.strip():
            return False
        mt = _run(["merge-tree", "--write-tree", base.stdout.strip(), expected_sha], worktree)
        tree = _run(["rev-parse", f"{remote_sha}^{{tree}}"], worktree)
        if mt.returncode != 0 or not mt.stdout.strip() or tree.returncode != 0:
            return False
        return mt.stdout.splitlines()[0].strip() == tree.stdout.strip()
    except (subprocess.TimeoutExpired, OSError) as e:
        _note_not_compared(errors, "_same_tree_on_remote_base", e)
        return False


@dataclass(frozen=True)
class PriorHeads:
    """The heads this run can vouch for while reconcile_remote_head moves the folder and
    the tracking ref. Until the move is proven, both may sit on a commit nobody checked."""
    local: str           # worktree HEAD
    pushed: str          # branch head on the remote
    open: bool = True    # False: a sync finished on a checked head; HEAD can be trusted


_prior_heads: dict[str, PriorHeads] = {}   # by real worktree path; the SIGTERM cleanup reads it


def _prior_key(worktree) -> str:
    return os.path.realpath(worktree or ".")


def prior_heads(worktree) -> PriorHeads | None:
    """The heads from before an unproven move of this folder, or None when HEAD and the
    tracking ref can be trusted."""
    p = _prior_heads.get(_prior_key(worktree))
    return p if p is not None and p.open else None


def forget_prior_heads(worktree) -> None:
    _prior_heads.pop(_prior_key(worktree), None)


def _open_prior_heads(worktree, local_sha, expected_sha) -> None:
    """Record the heads before the first fetch. A record left open by an earlier call stays
    when HEAD has moved since: HEAD then sits on a commit nobody checked. After a finished
    sync, that sync's head is the pushed one, even if the caller still passes the older sha."""
    key = _prior_key(worktree)
    old = _prior_heads.get(key)
    if old is not None and old.open and old.local != local_sha:
        return
    synced = old is not None and not old.open and old.local == local_sha
    _prior_heads[key] = PriorHeads(local_sha or expected_sha,
                                   local_sha if synced else expected_sha)


def hold_prior_heads(worktree, local_sha, pushed_sha, *, run_git=None) -> PriorHeads | None:
    """Record HEAD and the last pushed head before an ownership check whose fetch may move
    the tracking ref to a tip nobody checked. local_sha stands in when HEAD cannot be read.
    Returns the record it replaced, for settle_prior_heads once the ref can be trusted."""
    _run = run_git or _default_run_git
    key = _prior_key(worktree)
    old = _prior_heads.get(key)
    try:
        r = _run(["rev-parse", "--verify", "--quiet", "HEAD^{commit}"], worktree)
        head = r.stdout.strip() if r.returncode == 0 else ""
    except (subprocess.TimeoutExpired, OSError):
        head = ""
    if old is None or not old.open:   # an open record already names older, checked heads
        head = head or local_sha
        _prior_heads[key] = PriorHeads(head, pushed_sha or head)
    return old


def settle_prior_heads(worktree, old: PriorHeads | None) -> None:
    """The tracking ref is back on a checked commit: put back the record hold_prior_heads
    replaced. An exit before this call leaves the hold in place on purpose."""
    if old is None:
        forget_prior_heads(worktree)
    else:
        _prior_heads[_prior_key(worktree)] = old


def reconcile_remote_head(pr, expected_sha, local_sha, branch, worktree, *,
                          gh_cmd=None, run_git=None, sleep=None,
                          allow_stacked_child=False) -> Reconcile:
    """Single decision function. Every guarded site calls this one function.

    match   — remote head equals expected_sha; no mutation.
    synced  — remote moved but is tree-equivalent to both expected_sha and local, is the same patch series as both rebased onto newer master, or is a GitHub "Update branch" merge of master onto expected_sha while local holds nothing unpushed, or is expected_sha's series rebased onto newer master while local only stacks update-branch merges on expected_sha; worktree reset to remote head.
    stacked-child — opt-in (allow_stacked_child=True): remote is expected_sha plus merged stacked child PR commits; worktree reset to remote head; the caller must restart review before arming.
    diverged — remote head has different content, the sync reset to a commit other than the checked head (error_kind is UNCHECKED_HEAD_KIND), an adopt was declined because tracked files have uncommitted edits (or `git status` failed; then error_kind is UNCOMMITTED_KIND), git refused or failed the sync (error_kind from sync_to_remote), or a comparison could not run and no arm proved equivalence (SYNC_FAILED_KIND); caller must fail closed with r.error_kind.
    Callers pass the worktree's real HEAD as local_sha (ciwatch._local_head); passing expected_sha there makes local_has_nothing_unpushed true without reading the worktree (backlog#2161).
    """
    def _match(sha: str) -> Reconcile:
        if local_sha == expected_sha:   # folder and remote agree: no earlier move is pending
            forget_prior_heads(worktree)
        return Reconcile("match", sha, "")

    ok, remote = remote_head_matches(pr, expected_sha, gh_cmd=gh_cmd, sleep=sleep)
    if ok:
        return _match(remote or expected_sha)

    # Remote head has moved. Check the ls-remote tie-breaker first: gh pr view can
    # lag right after a push and briefly report the previous head. If ls-remote says
    # the branch still points at expected_sha, treat it as a match.
    _run = run_git or _default_run_git
    _branch = branch
    if not _branch:
        try:
            br = _run(["rev-parse", "--abbrev-ref", "HEAD"], worktree)
            _branch = br.stdout.strip() if br.returncode == 0 else ""
        except (subprocess.TimeoutExpired, OSError):
            _branch = ""
    # git prints "HEAD" when no branch is checked out, and callers pass that through.
    # origin/HEAD is a symref to origin/master, so using it as a branch would move
    # origin/master.
    detached = _branch == "HEAD"
    if detached:
        _branch = ""
    if _branch:
        try:
            ls = netretry.call_rc(lambda: _run(["ls-remote", "origin", f"refs/heads/{_branch}"], worktree),
                                  label="git ls-remote")
            if ls.returncode == 0 and ls.stdout.strip():
                ls_sha = ls.stdout.strip().split()[0]
                if ls_sha == expected_sha:
                    return _match(expected_sha)
        except (subprocess.TimeoutExpired, OSError):
            pass

    _open_prior_heads(worktree, local_sha, expected_sha)   # before the first fetch

    # The equivalence checks fetch, which moves the tracking ref to a head we have
    # not synced. A later push would lease on it and overwrite that head's work.
    def _keep_lease() -> None:
        if _branch and not restore_tracking_ref("origin", _branch, expected_sha, worktree,
                                                run_git=run_git):
            log.error("reconcile_remote_head: could not restore origin/%s to %s",
                      _branch, expected_sha[:8])

    def _sync(branch_name: str) -> str:
        if not branch_name:
            why = ("no branch is checked out" if detached
                   else "git could not name the checked-out branch")
            raise HarnessError(SYNC_FAILED_KIND, f"could not update this folder: {why}, "
                               "so its remote branch is unknown")
        try:
            return sync_to_remote(branch_name, worktree, run_git=run_git)
        except HarnessError:
            _keep_lease()
            raise

    def _refused(e: HarnessError) -> Reconcile:
        # Returned, not raised, so callers disarm auto-merge and record the outcome.
        log.error("reconcile_remote_head: %s", e.detail)
        return Reconcile("diverged", remote, e.detail, error_kind=e.kind)

    def _decline() -> Reconcile:
        _keep_lease()
        why = (f"remote head moved {expected_sha[:8]} -> {remote[:8]}; not synced: tracked "
               "files have uncommitted edits, or git status failed")
        log.error("reconcile_remote_head: %s", why)
        return Reconcile("diverged", remote, why, error_kind=UNCOMMITTED_KIND)

    def _unchecked(new_sha: str) -> Reconcile:
        # A push landed after the checks, or gh lagged: nothing vetted new_sha. The folder
        # already holds it, so HEAD..origin/<branch> would show the owner nothing.
        _keep_lease()
        why = (f"remote head diverged: checked {remote[:8]} but the sync reset to "
               f"unchecked {new_sha[:8]}")
        log.error("reconcile_remote_head: %s", why)
        return Reconcile("diverged", remote, why, error_kind=UNCHECKED_HEAD_KIND)

    def _settle_heads(is_open: bool) -> None:
        _prior_heads[_prior_key(worktree)] = PriorHeads(remote, remote, is_open)

    def _adopt(kind: str) -> Reconcile:
        _settle_heads(True)    # remote is proven to hold this run's work; HEAD is not there yet
        if not tracked_tree_is_clean(worktree, run_git=run_git):
            try:
                head = _run(["rev-parse", "HEAD"], worktree)
            except (subprocess.TimeoutExpired, OSError):
                return _decline()
            if head.returncode != 0 or head.stdout.strip() != remote:
                return _decline()
            # Already at the remote head: nothing to sync, so the edits are not at risk.
            _settle_heads(False)
            return Reconcile(
                "synced", remote,
                f"remote head moved {expected_sha[:8]} -> {remote[:8]}; {kind}; "
                "folder already there")
        try:
            new_sha = _sync(_branch)
        except HarnessError as e:
            return _refused(e)
        if new_sha != remote:
            return _unchecked(new_sha)
        _settle_heads(False)
        return Reconcile(
            "synced", new_sha,
            f"remote head moved {expected_sha[:8]} -> {remote[:8]}; {kind}; synced"
        )

    # Why a comparison could not run. Any arm that proves equivalence still adopts; only
    # when none does do these turn "different content" into "could not check".
    errors: list[str] = []

    # Matching local is not enough: a commit made and pushed from this worktree during
    # the watch makes local and remote agree on work that expected_sha never had.
    expected_series_rebased = False
    carries_expected = (local_sha == expected_sha
                        or content_equivalent(expected_sha, remote, worktree, run_git=run_git, errors=errors))
    if not carries_expected:
        expected_series_rebased = patch_series_equivalent(expected_sha, remote, worktree, run_git=run_git, errors=errors)
        carries_expected = expected_series_rebased and _same_tree_on_remote_base(
            expected_sha, remote, worktree, run_git=run_git, errors=errors)
    if carries_expected and content_equivalent(local_sha, remote, worktree, run_git=run_git, errors=errors):
        return _adopt("tree-equivalent")
    if carries_expected and patch_series_equivalent(local_sha, remote, worktree, run_git=run_git, errors=errors):
        if _same_tree_on_remote_base(local_sha, remote, worktree, run_git=run_git, errors=errors):
            log.info("reconcile_remote_head: remote %s is the same patch series as %s rebased "
                     "onto newer master; adopting", remote[:8], local_sha[:8])
            return _adopt("patch-series-equivalent (rebased onto newer master)")
    # The update-branch arm proves the remote adds only master on top of expected_sha.
    # It says nothing about local commits past expected_sha, and _adopt resets them away,
    # so it applies only when the remote already holds every local commit (backlog#2036).
    # Compare local with remote, not expected_sha: an earlier call (start_background_watch)
    # may have moved the worktree to an earlier merge while the caller still passes the old
    # expected_sha. The predicate runs first because it fetches the remote head.
    if (update_branch_merge_equivalent(expected_sha, remote, worktree, run_git=run_git, errors=errors)
            and local_has_nothing_unpushed(local_sha, remote, worktree, run_git=run_git, errors=errors)):
        log.info("reconcile_remote_head: remote %s is an update-branch merge of master onto "
                 "%s; adopting", remote[:8], expected_sha[:8])
        return _adopt("update-branch merge of master")
    # An earlier call (start_background_watch) may have moved this folder to an update-branch
    # merge. If the remote was then rebased, the local merge matches no arm above. Adopting
    # drops only merges of master: each is a clean merge whose tree git reproduces, stacked
    # on expected_sha, and the remote holds the whole expected series (backlog#2677).
    if (expected_series_rebased
            and update_branch_merge_equivalent(expected_sha, local_sha, worktree, run_git=run_git, errors=errors)
            and _same_tree_on_remote_base(expected_sha, remote, worktree, run_git=run_git, errors=errors)):
        log.info("reconcile_remote_head: remote %s is %s rebased onto newer master, and local %s "
                 "only adds update-branch merges; adopting", remote[:8], expected_sha[:8], local_sha[:8])
        return _adopt("reviewed series rebased onto newer master; local only added update-branch merges")
    if allow_stacked_child:  # opt-in: only post-review call sites restart on this
        child_prs = stacked_child_merge_equivalent(expected_sha, local_sha, remote, _branch,
                                                   worktree, run_git=run_git, gh_cmd=gh_cmd,
                                                   errors=errors)
        if child_prs:
            if not tracked_tree_is_clean(worktree, run_git=run_git):
                return _decline()
            try:
                child_sha = _sync(_branch)
            except HarnessError as e:
                return _refused(e)
            if child_sha != remote:
                return _unchecked(child_sha)
            names = ", ".join(f"#{n}" for n in child_prs)
            log.info("reconcile_remote_head: remote %s adds merged stacked child PR(s) %s "
                     "onto %s; adopting for re-review", remote[:8], names, expected_sha[:8])
            return Reconcile(
                "stacked-child", child_sha,
                f"remote head moved {expected_sha[:8]} -> {remote[:8]}; merged stacked "
                f"child PR(s) {names}; synced", child_prs=child_prs)
    _keep_lease()
    if errors:
        why = (f"could not check remote head {remote[:8]} against {expected_sha[:8]}: "
               f"{errors[0]}")
        log.error("reconcile_remote_head: %s", why)
        return Reconcile("diverged", remote, why, error_kind=SYNC_FAILED_KIND)
    log.error(
        "reconcile_remote_head: remote head %s diverged from %s with different content",
        remote[:8] if remote else "?", expected_sha[:8] if expected_sha else "?"
    )
    return Reconcile(
        "diverged", remote,
        f"remote head {remote[:8]} diverged from {expected_sha[:8]} with different content"
    )
